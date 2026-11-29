"""Bounded Google-front-end discovery; factual routing idea credited to gdirect.

No third-party relay, SNI substitution, certificate bypass or system proxy is
used here. This implementation is independent; gdirect is not vendored.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import ipaddress
from itertools import zip_longest
import json
import os
from pathlib import Path
import socket
import tempfile
import time

CACHE = Path.home() / ".config" / "yun" / "drive" / "endpoints.json"
TTL = 24 * 3600
# Google service front-end families, not arbitrary Google Cloud tenant addresses.
# Ownership and TLS/HTTP are independent checks: membership never replaces TLS.
GFE6 = tuple(ipaddress.ip_network(p) for p in (
    "2404:6800::/32", "2607:f8b0::/32", "2a00:1450::/32", "2800:3f0::/32"))
GFE4 = tuple(ipaddress.ip_network(p) for p in (
    "142.250.0.0/15", "172.217.0.0/16", "172.253.0.0/16",
    "173.194.0.0/16", "74.125.0.0/16", "192.178.0.0/15",
    "64.233.160.0/19", "66.102.0.0/20", "108.177.0.0/17",
    "209.85.128.0/17", "216.58.192.0/19", "216.239.32.0/19"))


def google_frontend(address):
    try:
        ip = ipaddress.ip_address(address)
        return ip.is_global and any(ip in net for net in (GFE6 if ip.version == 6 else GFE4))
    except ValueError:
        return False


def route_identity(route):
    facts = [route.name, route.index, sorted(route.addresses), sorted(route.dns)]
    return hashlib.sha256(json.dumps(facts, separators=(",", ":")).encode()).hexdigest()


def candidates(route, limit=256):
    if not 1 <= limit <= 512:
        raise ValueError("Discovery is bounded to 1..512 public Google endpoints")
    v4 = (f"{a}.{b}.{c}.{d}" for a, b in ((192, 178), (192, 179),
          (142, 250), (142, 251), (172, 217), (172, 253))
          for c in range(0, 256, 16) for d in (100, 113))
    has_v6 = any(ipaddress.ip_address(a.split("%")[0]).version == 6 and
                 ipaddress.ip_address(a.split("%")[0]).is_global for a in route.addresses)
    v6 = (f"{prefix}:{site:x}:{subnet:x}::64"
          for prefix in ("2404:6800", "2607:f8b0", "2a00:1450", "2800:3f0")
          for site in range(0x4001, 0x4009) for subnet in range(0xc00, 0xc08)) if has_v6 else ()
    result = []
    for pair in zip_longest(v6, v4):
        for address in pair:
            if address and google_frontend(address):
                result.append(address)
                if len(result) >= limit:
                    return result
    return result


def discover(route, binder, verifier, limit=256):
    """verifier checks original-hostname TLS and BOTH Drive and OAuth endpoints."""
    addresses = candidates(route, limit)
    started = time.monotonic()
    def tcp(address):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_STREAM) as stream:
                stream.settimeout(1.5)
                binder(stream, route)
                stream.connect((address, 443))
            return address
        except (OSError, RuntimeError, ValueError):
            return None
    with ThreadPoolExecutor(max_workers=24) as pool:
        opened = [a for a in pool.map(tcp, addresses) if a]
    # Bound the expensive TLS/API phase too. A TCP accept is never proof of a route.
    verified = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for address, proof in zip(opened[:24], pool.map(verifier, opened[:24])):
            if proof.get("ready") and len(proof.get("observations", [])) == 2 and all(
                    o.get("reachable") and o.get("http_status") in
                    {200, 400, 401, 403, 404, 405} for o in proof["observations"]):
                verified.append({"address": address, "observations": proof["observations"]})
    return {"ready": bool(verified), "interface": route.name, "candidates": len(addresses),
            "tcp_open": len(opened), "verified": verified[:8],
            "seconds": round(time.monotonic() - started, 2),
            "proxy_fallback": False, "certificate_validation": "original_google_hostname",
            "scope": "network only; OAuth and an authenticated upload are not verified"}


def load_cache(route, path=CACHE, now=None):
    now = time.time() if now is None else now
    try:
        path = Path(path)
        if path.is_symlink() or path.stat().st_size > 65536:
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        created = data["created_at"]
        if (data.get("version") != 1 or data.get("route_identity") != route_identity(route) or
                not isinstance(created, (int, float)) or not 0 <= now - created < TTL):
            return []
        addresses = data["addresses"]
        if not isinstance(addresses, list) or any(not isinstance(a, str) or not google_frontend(a) for a in addresses):
            return []
        return list(dict.fromkeys(addresses))[:8]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_cache(route, proof, path=CACHE):
    if not proof.get("ready"):
        raise ValueError("An unverified result cannot become a transfer route")
    addresses = [item["address"] for item in proof.get("verified", [])]
    if not addresses or any(not google_frontend(a) for a in addresses):
        raise ValueError("Only verified public Google service front ends can be cached")
    path = Path(path).expanduser().absolute()
    if path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Network state must stay outside the shared skill")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "created_at": time.time(), "route_identity": route_identity(route),
            "addresses": addresses[:8], "proxy_fallback": False}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix="routes-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
