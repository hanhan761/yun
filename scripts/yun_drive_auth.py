"""One-time, user-controlled OAuth; token exchange uses the verified direct dialer."""
import base64
import configparser
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import os
from pathlib import Path
import queue
import re
import secrets
import ssl
import threading
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

class AuthorizationError(RuntimeError):
    pass


def desktop_client(path):
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]) or path.stat().st_size > 65536:
        raise AuthorizationError("private_desktop_client_required")
    data = json.loads(path.read_text(encoding="utf-8"))
    client = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(client, dict):
        raise AuthorizationError("desktop_client_required_not_web_or_service_account")
    identifier, secret = client.get("client_id"), client.get("client_secret")
    if (not isinstance(identifier, str) or
            not re.fullmatch(r"[A-Za-z0-9._-]{8,256}\.apps\.googleusercontent\.com", identifier) or
            not isinstance(secret, str) or not 1 <= len(secret) <= 4096):
        raise AuthorizationError("invalid_desktop_client")
    return {"client_id": identifier, "client_secret": secret}


def callback_server(state):
    received = queue.Queue(maxsize=1)
    accepted = threading.Event()
    callback_lock = threading.Lock()
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            parsed = urlsplit(self.path)
            values = parse_qs(parsed.query)
            expected_host = f"127.0.0.1:{self.server.server_address[1]}"
            valid = (parsed.path == "/callback" and self.headers.get("Host") == expected_host and
                     len(values.get("state", [])) == 1 and
                     hmac.compare_digest(values["state"][0].encode(), state.encode()))
            if not valid:
                self.send_error(400, "Invalid authorization response")
                return
            if values.get("error"):
                result = {"error": "authorization_declined"}
            elif len(values.get("code", [])) == 1:
                result = {"code": values["code"][0]}
            else:
                self.send_error(400, "Authorization code missing")
                return
            with callback_lock:
                if accepted.is_set():
                    self.send_error(409, "Response already received")
                    return
                accepted.set()
                received.put_nowait(result)
            body = b"Authorization received. You may close this tab."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Callback)
    server.daemon_threads = True
    return server, received


def token_exchange(dialer, fields):
    host = "oauth2.googleapis.com"
    body = urlencode(fields).encode()
    with dialer.connect(host) as raw:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as secured:
            head = (f"POST /token HTTP/1.1\r\nHost: {host}\r\n"
                    "Content-Type: application/x-www-form-urlencoded\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n")
            secured.sendall(head.encode() + body)
            response = http.client.HTTPResponse(secured)
            response.begin()
            data = response.read(65537)
            if response.status != 200 or len(data) > 65536:
                raise AuthorizationError("direct_token_exchange_failed")
            result = json.loads(data)
    if not isinstance(result, dict) or not all(isinstance(result.get(k), str) and result[k]
                                               for k in ("access_token", "refresh_token")):
        raise AuthorizationError("offline_access_token_missing")
    return result


def save_config(path, remote, client, token, binary, hidden_run):
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]) or path.exists():
        raise AuthorizationError("new_private_config_path_required")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,62}", remote):
        raise AuthorizationError("invalid_remote_name")
    # Rclone's reversible obfuscation is its required config encoding, not encryption.
    # The secret travels only over private stdin, never argv or tool output.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RCLONE_")}
    obscured = hidden_run([str(binary), "obscure", "-"], input=client["client_secret"].encode(),
                          capture_output=True, env=env, timeout=10)
    if obscured.returncode:
        raise AuthorizationError("client_config_encoding_failed")
    encoded = obscured.stdout.decode("ascii").strip()
    lifetime = token.get("expires_in", 3600)
    if type(lifetime) is not int or not 1 <= lifetime <= 86400:
        raise AuthorizationError("invalid_token_expiry")
    expiry = (datetime.now(timezone.utc) + timedelta(seconds=lifetime)).isoformat().replace("+00:00", "Z")
    saved_token = {"access_token": token["access_token"], "refresh_token": token["refresh_token"],
                   "token_type": "Bearer", "expiry": expiry}
    parser = configparser.ConfigParser(interpolation=None)
    parser[remote] = {"type": "drive", **client, "client_secret": encoded,
                      "scope": "drive.file", "token": json.dumps(saved_token, separators=(",", ":"))}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        parser.write(stream)
        stream.flush()
        os.fsync(stream.fileno())


def authorize(args, dialer, find_binary, hidden_run):
    if not args.allow_browser_proxy:
        raise AuthorizationError("initial_browser_network_permission_required")
    if not 30 <= args.timeout <= 900:
        raise AuthorizationError("authorization_timeout_out_of_bounds")
    status = dialer.probe()
    if not status["ready"]:
        raise AuthorizationError("no_verified_direct_token_route")
    config = args.config.expanduser().resolve()
    if config.is_relative_to(Path(__file__).resolve().parents[1]) or config.exists():
        raise AuthorizationError("new_private_config_path_required")
    client = desktop_client(args.client_json)
    binary = find_binary(args.rclone)
    if not binary:
        raise AuthorizationError("official_rclone_required")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    server, received = callback_server(state)
    redirect = f"http://127.0.0.1:{server.server_address[1]}/callback"
    fields = {"client_id": client["client_id"], "redirect_uri": redirect,
              "response_type": "code", "scope": "https://www.googleapis.com/auth/drive.file",
              "access_type": "offline", "prompt": "consent", "state": state,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(fields)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if not webbrowser.open(url, new=2):
            raise AuthorizationError("browser_could_not_open")
        try:
            result = received.get(timeout=args.timeout)
        except queue.Empty:
            raise AuthorizationError("user_authorization_timed_out") from None
        if "error" in result:
            raise AuthorizationError("user_declined_authorization")
        token = token_exchange(dialer, {"client_id": client["client_id"],
            "client_secret": client["client_secret"], "code": result["code"],
            "code_verifier": verifier, "redirect_uri": redirect, "grant_type": "authorization_code"})
        save_config(config, args.remote, client, token, binary, hidden_run)
        return {"status": "authorized", "remote": args.remote, "scope": "drive.file",
                "browser_network_exception": "user-approved one-time login",
                "token_exchange_proxy_used": False, "file_upload_verified": False}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
