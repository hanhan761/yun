#!/usr/bin/env python3
"""Google Drive transfers over a physical-interface-only, short-lived local gate.

The gate never forwards to an external proxy. Rclone owns OAuth and Drive
semantics; secrets remain in the user's private rclone configuration.
"""
from __future__ import annotations

import argparse
import base64
import configparser
from contextlib import contextmanager
from dataclasses import dataclass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

PRIVATE_ROOT = Path.home() / ".config" / "yun" / "drive"
DEFAULT_CONFIG = PRIVATE_ROOT / "rclone.conf"
GOOGLE_PROBES = (
    ("www.googleapis.com", "/upload/drive/v3/files?uploadType=resumable"),
    ("oauth2.googleapis.com", "/token"),
)
DENY_NAMES = {".git", ".ssh", ".config", ".venv", "venv", "node_modules",
              "__pycache__", "secrets", "credentials", "private", "state"}
DENY_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".dpapi", ".db", ".sqlite",
                 ".sqlite3", ".log", ".conf"}
REMOTE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,62}$")


class DriveError(RuntimeError):
    pass


def hidden_run(argv, **kwargs):
    return subprocess.run(argv, creationflags=subprocess.CREATE_NO_WINDOW
                          if os.name == "nt" else 0, **kwargs)


@dataclass(frozen=True)
class Route:
    name: str
    index: int
    addresses: tuple[str, ...]
    dns: tuple[str, ...]
    physical: bool = True

    def validate(self):
        if not self.physical or not self.name or self.index < 1:
            raise DriveError("A verified, active physical network interface is required")
        if re.search(r"clash|tun(?:nel)?|vpn|tailscale|wireguard|loopback", self.name, re.I):
            raise DriveError("Tunnel interfaces are not an unmetered physical route")
        if not self.addresses or not self.dns:
            raise DriveError("Physical interface has no usable source address or DNS server")
        return self


def interfaces():
    if os.name == "nt":
        script = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new()
$items=@(Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up'} | ForEach-Object {
  $i=$_.ifIndex
  [pscustomobject]@{name=$_.Name;index=$i;physical=$_.HardwareInterface
    addresses=@(Get-NetIPAddress -InterfaceIndex $i -ErrorAction SilentlyContinue |
      Where-Object {$_.AddressState -eq 'Preferred'} | Select-Object -ExpandProperty IPAddress)
    dns=@(Get-DnsClientServerAddress -InterfaceIndex $i -ErrorAction SilentlyContinue |
      ForEach-Object {$_.ServerAddresses})}
})
ConvertTo-Json -InputObject $items -Depth 4 -Compress
"""
        executable = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) /
                         "System32/WindowsPowerShell/v1.0/powershell.exe")
        result = hidden_run([executable, "-NoProfile", "-NonInteractive",
                             "-WindowStyle", "Hidden", "-Command", script],
                            capture_output=True, timeout=15)
        if result.returncode:
            raise DriveError("Unable to inspect physical Windows network interfaces")
        records = json.loads(result.stdout.decode("utf-8-sig"))
    elif sys.platform.startswith("linux"):
        result = hidden_run(["ip", "-j", "address", "show", "up"],
                            capture_output=True, text=True, timeout=10)
        if result.returncode:
            raise DriveError("Unable to inspect Linux network interfaces")
        dns = []
        for line in Path("/etc/resolv.conf").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0] == "nameserver":
                candidate = ipaddress.ip_address(fields[1])
                if not candidate.is_loopback:
                    dns.append(str(candidate))
        records = [{"name": r["ifname"], "index": r["ifindex"],
                    "physical": (Path("/sys/class/net") / r["ifname"] / "device").exists(),
                    "addresses": [a["local"] for a in r.get("addr_info", [])
                                  if a.get("scope") == "global"], "dns": dns}
                   for r in json.loads(result.stdout)]
    else:
        raise DriveError("Strict interface binding is implemented for Windows and Linux only")
    return [Route(str(r["name"]), int(r["index"]), tuple(r["addresses"]),
                  tuple(r["dns"]), bool(r["physical"])) for r in records]


def choose_route(name=None):
    candidates = [r for r in interfaces() if r.physical and (name is None or r.name == name)]
    if len(candidates) != 1:
        raise DriveError("Specify --interface from doctor; no unique physical route")
    return candidates[0].validate()


def bind_socket(sock, route):
    """Interface selection is mandatory, not just a source-address preference."""
    route.validate()
    if os.name == "nt":
        level = socket.IPPROTO_IPV6 if sock.family == socket.AF_INET6 else socket.IPPROTO_IP
        order = "=I" if sock.family == socket.AF_INET6 else "!I"
        sock.setsockopt(level, 31, struct.pack(order, route.index))
    elif sys.platform.startswith("linux"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE,
                        route.name.encode("ascii") + b"\0")
    else:
        raise DriveError("Cannot enforce a physical interface on this platform")
    for address in route.addresses:
        item = ipaddress.ip_address(address.split("%")[0])
        wanted = socket.AF_INET6 if item.version == 6 else socket.AF_INET
        if wanted == sock.family and not (item.is_link_local or item.is_loopback):
            sock.bind((str(item), 0))
            return
    raise DriveError("No matching source address on the selected physical interface")


def _skip_name(data, offset):
    for _ in range(128):
        if offset >= len(data):
            raise DriveError("Truncated DNS name")
        size = data[offset]
        offset += 1
        if size == 0:
            return offset
        if size & 0xC0 == 0xC0:
            if offset >= len(data):
                raise DriveError("Truncated DNS pointer")
            return offset + 1
        if size > 63 or offset + size > len(data):
            raise DriveError("Invalid DNS label")
        offset += size
    raise DriveError("Invalid DNS name length")


def parse_dns(data, identifier, qtype):
    if len(data) < 12:
        raise DriveError("Truncated DNS response")
    ident, flags, questions, answers, _, _ = struct.unpack("!6H", data[:12])
    if ident != identifier or not flags & 0x8000 or flags & 0x0200:
        raise DriveError("Mismatched or truncated DNS response")
    if flags & 0xF:
        return []
    if questions != 1 or answers > 256:
        raise DriveError("Invalid DNS response bounds")
    offset = _skip_name(data, 12) + 4
    result = []
    for _ in range(answers):
        offset = _skip_name(data, offset)
        if offset + 10 > len(data):
            raise DriveError("Truncated DNS record")
        typ, cls, _, size = struct.unpack("!HHIH", data[offset:offset + 10])
        offset += 10
        payload = data[offset:offset + size]
        if len(payload) != size:
            raise DriveError("Truncated DNS record data")
        if typ == qtype and cls == 1 and size == (4 if qtype == 1 else 16):
            result.append(str(ipaddress.ip_address(payload)))
        offset += size
    return result


def dns_query(route, hostname, qtype, timeout=3):
    identifier = secrets.randbelow(65536)
    labels = hostname.encode("ascii").split(b".")
    if any(not label or len(label) > 63 for label in labels):
        raise DriveError("Invalid DNS hostname")
    name = b"".join(bytes([len(label)]) + label for label in labels) + b"\0"
    packet = struct.pack("!6H", identifier, 0x0100, 1, 0, 0, 0) + name + struct.pack("!HH", qtype, 1)
    for server in route.dns[:2]:
        try:
            ip = ipaddress.ip_address(server.split("%")[0])
            family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout)
                bind_socket(sock, route)
                sock.connect((str(ip), 53))
                sock.send(packet)
                return parse_dns(sock.recv(8192), identifier, qtype)
        except (OSError, ValueError, DriveError):
            continue
    raise DriveError("Physical-interface DNS is unavailable; no system/proxy DNS fallback")


def allowed_host(host):
    return (host in {"accounts.google.com", "drive.google.com"} or
            host == "googleapis.com" or host.endswith(".googleapis.com") or
            host.endswith(".googleusercontent.com"))


class Dialer:
    def __init__(self, route, timeout=4, pins=None):
        self.route = route.validate()
        self.timeout = timeout
        self.pins = pins or {}
        self.endpoints = ()

    def resolve(self, host):
        if host in self.pins:
            addresses = self.pins[host]
        elif self.endpoints:
            addresses = self.endpoints
        else:
            addresses = []
            for qtype in (28, 1):
                try:
                    addresses.extend(dns_query(self.route, host, qtype))
                except DriveError:
                    pass
        # Fake-IP, local/private addresses and proxy listeners cannot carry file data.
        return list(dict.fromkeys(a for a in addresses if ipaddress.ip_address(a).is_global))[:6]

    def connect(self, host, port=443):
        if not allowed_host(host) or port != 443:
            raise DriveError("Only approved Google HTTPS destinations are permitted")
        deadline = time.monotonic() + 12
        for address in self.resolve(host):
            if time.monotonic() >= deadline:
                break
            item = ipaddress.ip_address(address)
            family = socket.AF_INET6 if item.version == 6 else socket.AF_INET
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                sock.settimeout(min(self.timeout, max(0.1, deadline - time.monotonic())))
                bind_socket(sock, self.route)
                sock.connect((address, port))
                return sock
            except (OSError, DriveError):
                sock.close()
        raise DriveError("Google is unreachable on the physical route; proxy fallback is forbidden")

    def probe(self):
        observations = []
        for host, path in GOOGLE_PROBES:
            try:
                with self.connect(host) as sock:
                    with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as secured:
                        secured.sendall(("HEAD " + path + " HTTP/1.1\r\nHost: " + host +
                                         "\r\nConnection: close\r\n\r\n").encode("ascii"))
                        first = secured.recv(1024).split(b"\r\n", 1)[0].decode("ascii")
                        if not re.fullmatch(r"HTTP/1\.[01] [1-5]\d\d(?: .*)?", first):
                            raise DriveError("Invalid Google HTTPS response")
                        observations.append({"host": host, "reachable": True,
                                             "http_status": int(first.split()[1])})
            except (OSError, ValueError, DriveError):
                observations.append({"host": host, "reachable": False,
                                     "reason": "direct_dns_tcp_or_tls_failed"})
        return {"ready": all(o["reachable"] for o in observations),
                "route": self.route.name, "proxy_fallback": False,
                "scope": "network reachability only; not an authenticated upload",
                "observations": observations}


class GateServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self, dialer):
        self.dialer = dialer
        self.secret = secrets.token_urlsafe(32)
        self.authorization = "Basic " + base64.b64encode(("yun:" + self.secret).encode()).decode()
        self.upstream_bytes = 0
        self.downstream_bytes = 0
        self.byte_lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(("127.0.0.1", 0), GateHandler)


class GateHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        if not hmac.compare_digest(self.headers.get("Proxy-Authorization", ""),
                                   self.server.authorization):
            self.send_error(407)
            return
        match = re.fullmatch(r"([a-z0-9.-]+):443", self.path)
        if not match or not allowed_host(match[1]) or not self.server.slots.acquire(False):
            self.send_error(403)
            return
        upstream = None
        try:
            upstream = self.server.dialer.connect(match[1])
            self.send_response(200, "Connection established")
            self.end_headers()
            self.wfile.flush()
            upstream.settimeout(30)
            self.connection.settimeout(30)
            self.close_connection = True
            idle_deadline = time.monotonic() + 120
            while time.monotonic() < idle_deadline:
                readers, _, _ = select.select([self.connection, upstream], [], [], 2)
                for reader in readers:
                    data = reader.recv(65536)
                    if not data:
                        return
                    outgoing = reader is self.connection
                    (upstream if outgoing else self.connection).sendall(data)
                    idle_deadline = time.monotonic() + 120
                    with self.server.byte_lock:
                        if outgoing:
                            self.server.upstream_bytes += len(data)
                        else:
                            self.server.downstream_bytes += len(data)
        except (OSError, DriveError):
            if upstream is None:
                self.send_error(502)
        finally:
            if upstream is not None:
                upstream.close()
            self.server.slots.release()


@contextmanager
def gate(dialer):
    server = GateServer(dialer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def safe_environment(server):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("RCLONE_") and
           k.upper() not in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "REQUEST_METHOD"}}
    url = f"http://yun:{server.secret}@127.0.0.1:{server.server_address[1]}"
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env[name] = url
    env.update({"NO_PROXY": "", "no_proxy": ""})
    return env


def validate_config(path, remote):
    if not REMOTE_NAME.fullmatch(remote):
        raise DriveError("Remote names cannot contain connection-string overrides")
    path = path.expanduser().resolve()
    root = Path(__file__).resolve().parents[1]
    if path.is_relative_to(root):
        raise DriveError("OAuth configuration must stay outside the shared skill/repository")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8") as stream:
            parser.read_file(stream)
    except (OSError, configparser.Error):
        raise DriveError("A private, locally authorized rclone configuration is required") from None
    if remote not in parser or parser[remote].get("type") != "drive":
        raise DriveError("Only a Google Drive remote is permitted")
    for section in parser.sections():
        if any(key.startswith(("override.", "global.")) or key in
               {"http_proxy", "proxy", "unix_socket", "no_check_certificate", "ca_cert"}
               for key in parser[section]):
            raise DriveError("Rclone configuration cannot override the guarded transport")
    return path


def excluded_name(name):
    lowered = name.casefold()
    return (lowered in DENY_NAMES or lowered.startswith((".env", "id_rsa", "id_ed25519")) or
            any(word in lowered for word in ("credential", "token", "password", "rclone.conf", "client_secret", "client-secret", "service_account", "authorized_user")) or
            Path(lowered).suffix in DENY_SUFFIXES)


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 1024)


def artifact_plan(source):
    source = Path(source).expanduser().absolute()
    if not source.exists() or linked(source):
        raise DriveError("Source must be an existing, non-linked file or directory")
    if excluded_name(source.name):
        raise DriveError("Credential/state roots are not cloud artifacts")
    if source.is_file():
        if any(c in source.name for c in "\r\n\0") or excluded_name(source.name):
            raise DriveError("Credential/state material is not a cloud artifact")
        return source.parent, [source.name], []
    accepted, excluded = [], []
    for directory, directories, files in os.walk(source, followlinks=False):
        here = Path(directory)
        kept = []
        for name in directories:
            path = here / name
            if excluded_name(name) or linked(path):
                excluded.append(path.relative_to(source).as_posix() + "/")
            else:
                kept.append(name)
        directories[:] = kept
        for name in files:
            path = here / name
            relative = path.relative_to(source).as_posix()
            if excluded_name(name) or linked(path):
                excluded.append(relative)
            elif any(c in relative for c in "\r\n\0"):
                raise DriveError("Artifact filenames cannot contain line delimiters")
            else:
                accepted.append(relative)
    if len(accepted) > 100000:
        raise DriveError("Artifact manifest exceeds the 100000-file bound")
    return source, sorted(accepted), sorted(excluded)


def rclone_binary(explicit=None):
    candidate = explicit or shutil.which("rclone")
    if not candidate:
        try:
            settings = json.loads((PRIVATE_ROOT / "tools.json").read_text(encoding="utf-8"))
            if not isinstance(settings, dict):
                return None
            candidate = settings.get("rclone_executable")
        except (OSError, ValueError, TypeError):
            return None
    if not isinstance(candidate, (str, Path)):
        return None
    path = Path(candidate).expanduser()
    return str(path) if path.is_absolute() and path.is_file() else None


def transfer(args, dialer):
    status = dialer.probe()
    if not status["ready"]:
        return {"status": "blocked", "reason": "no_verified_direct_route", **status}, 2
    binary = rclone_binary(args.rclone)
    if not binary or not Path(binary).is_file():
        raise DriveError("Install official rclone locally; no transfer was attempted")
    config = validate_config(args.config, args.remote)
    if args.destination.startswith(("/", "\\")) or any(
            p in {"..", "."} for p in args.destination.replace("\\", "/").split("/")):
        raise DriveError("Destination must be a relative Drive folder, without traversal")
    source, files, excluded = artifact_plan(args.source)
    if not files:
        raise DriveError("No permitted artifacts to upload")
    destination = args.remote + ":" + args.destination
    with gate(dialer) as server, tempfile.TemporaryDirectory(prefix="yun-drive-manifest-") as directory:
        listing = Path(directory) / "files.txt"
        listing.write_text("".join(name + "\n" for name in files), encoding="utf-8")
        common = [str(binary), "--config", str(config), "--files-from-raw", str(listing),
                  "--no-check-certificate=false", "--checkers", "2",
                  "--retries", "2", "--low-level-retries", "3", "--stats", "0"]
        copied = hidden_run(common + ["copy", str(source), destination, "--immutable",
                                     "--checksum", "--transfers", "2"],
                            env=safe_environment(server), capture_output=True, timeout=args.timeout)
        verified = None
        if copied.returncode == 0:
            verified = hidden_run(common + ["check", str(source), destination, "--one-way"],
                                  env=safe_environment(server), capture_output=True, timeout=args.timeout)
        success = copied.returncode == 0 and verified is not None and verified.returncode == 0
        result = {"status": "verified" if success else "failed", "files": len(files),
                  "excluded_count": len(excluded), "proxy_fallback": False,
                  "route": dialer.route.name, "transport": "physical-interface-only",
                  "upstream_wire_bytes": server.upstream_bytes,
                  "downstream_wire_bytes": server.downstream_bytes,
                  "copy_exit": copied.returncode,
                  "verification_exit": None if verified is None else verified.returncode}
    # A checksum check, not a process launch or progress bar, determines success.
    return result, 0 if success else 1



def remote_operation(args, dialer):
    status = dialer.probe()
    if not status["ready"]:
        return {"status": "blocked", "reason": "no_verified_direct_route", **status}, 2
    binary = rclone_binary(args.rclone)
    if not binary or not Path(binary).is_file():
        raise DriveError("Official rclone is required")
    config = validate_config(args.config, args.remote)
    folder = args.folder.replace("\\", "/")
    if folder.startswith("/") or any(p in {".", ".."} for p in folder.split("/")):
        raise DriveError("Remote folder must be relative")
    remote = args.remote + ":" + folder
    with gate(dialer) as server:
        common = [str(binary), "--config", str(config), "--no-check-certificate=false",
                  "--retries", "2", "--low-level-retries", "3", "--stats", "0"]
        if args.command == "list":
            command = ["lsjson", remote, "--max-depth", "1"]
        elif args.command == "quota":
            command = ["about", args.remote + ":", "--json"]
        else:
            destination = args.destination.expanduser().absolute()
            if linked(destination) if destination.exists() else False:
                raise DriveError("Download destination cannot be a linked directory")
            if destination.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
                raise DriveError("Cloud data cannot be downloaded into the shared skill")
            destination.mkdir(parents=True, exist_ok=True)
            command = ["copy", remote, str(destination), "--immutable", "--checksum"]
        completed = hidden_run(common + command, env=safe_environment(server),
                               capture_output=True, timeout=args.timeout)
        result = {"status": "completed" if completed.returncode == 0 else "failed",
                  "proxy_fallback": False, "route": dialer.route.name,
                  "exit_code": completed.returncode}
        if completed.returncode == 0 and args.command != "download":
            if len(completed.stdout) > 16 * 1024 * 1024:
                raise DriveError("Listing response exceeds its output bound")
            result["items" if args.command == "list" else "quota"] = json.loads(completed.stdout)
        elif completed.returncode == 0:
            checked = hidden_run(common + ["check", remote, str(destination), "--one-way"],
                                 env=safe_environment(server), capture_output=True,
                                 timeout=args.timeout)
            result["verification_exit"] = checked.returncode
            result["status"] = "verified" if checked.returncode == 0 else "failed"
            result["exit_code"] = checked.returncode
        result.update(upstream_wire_bytes=server.upstream_bytes,
                      downstream_wire_bytes=server.downstream_bytes)
        return result, 0 if result["exit_code"] == 0 else 1


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "archive":
        import yun_drive_archive
        return yun_drive_archive.main(arguments[1:], sys.modules[__name__])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Offline interface/dependency inventory; no credentials printed")
    for name in ("probe", "discover", "authorize", "upload", "list", "download", "quota"):
        part = sub.add_parser(name)
        part.add_argument("--interface", required=True)
        part.add_argument("--route-cache", type=Path)
        if name == "discover":
            part.add_argument("--limit", type=int, default=256)
        if name == "authorize":
            part.add_argument("--client-json", type=Path, required=True)
            part.add_argument("--allow-browser-proxy", action="store_true")
        if name == "upload":
            part.add_argument("--source", type=Path, required=True)
            part.add_argument("--destination", required=True)
        elif name in {"list", "download", "quota"}:
            part.add_argument("--folder", default="")
            if name == "download":
                part.add_argument("--destination", type=Path, required=True)
        if name not in {"probe", "discover"}:
            part.add_argument("--remote", default="gdrive")
            part.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
            part.add_argument("--rclone", type=Path)
            part.add_argument("--timeout", type=int, default=600 if name == "authorize" else 3600)
    plan = sub.add_parser("plan", help="Offline allowlisted artifact inventory")
    plan.add_argument("--source", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            result = {"status": "inventory", "rclone_installed": bool(rclone_binary()),
                      "private_config_present": DEFAULT_CONFIG.is_file(),
                      "interfaces": [{"name": r.name, "index": r.index, "physical": r.physical}
                                     for r in interfaces()], "proxy_fallback": False}
            code = 0
        elif args.command == "plan":
            _, files, excluded = artifact_plan(args.source)
            result = {"files": files, "excluded": excluded, "network_used": False}
            code = 0
        else:
            import yun_drive_routes as routes
            route = choose_route(args.interface)
            cache = args.route_cache or routes.CACHE
            dialer = Dialer(route)
            dialer.endpoints = routes.load_cache(route, cache)
            if args.command == "discover":
                def verify_endpoint(address):
                    pinned = {host: [address] for host, _ in GOOGLE_PROBES}
                    return Dialer(route, timeout=3, pins=pinned).probe()
                result = routes.discover(route, bind_socket, verify_endpoint, args.limit)
                if result["ready"]:
                    routes.save_cache(route, result, cache)
                code = 0 if result["ready"] else 2
            elif args.command == "authorize":
                import yun_drive_auth as oauth
                try:
                    result = oauth.authorize(args, dialer, rclone_binary, hidden_run)
                    code = 0
                except oauth.AuthorizationError as error:
                    result = {"status": "blocked", "reason": str(error), "proxy_fallback": False}
                    code = 2
            elif args.command == "probe":
                result = dialer.probe()
                code = 0 if result["ready"] else 2
            else:
                if not 1 <= args.timeout <= 86400:
                    raise DriveError("Transfer timeout must be between 1 and 86400 seconds")
                result, code = (transfer(args, dialer) if args.command == "upload"
                                else remote_operation(args, dialer))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    except (DriveError, OSError, ValueError, subprocess.TimeoutExpired):
        # Never print exception text from a credential-bearing library/command.
        print(json.dumps({"status": "blocked", "reason": "configuration_or_direct_transport_failed",
                          "proxy_fallback": False}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
