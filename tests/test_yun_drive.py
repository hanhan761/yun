"""Offline behavioral tests for the no-paid-proxy storage boundary."""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("yun_drive_tests_module", ROOT / "scripts/yun_drive.py")
drive = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = drive
spec.loader.exec_module(drive)


class DriveBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.route = drive.Route("WLAN", 24, ("192.0.2.5", "2001:db8::5"), ("192.0.2.1",))
        self.temp = tempfile.TemporaryDirectory(prefix="yun-drive-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def config(self, extra=""):
        file = self.root / "authorized.conf"
        file.write_text("[gdrive]\ntype = drive\n" + extra, encoding="utf-8")
        return file

    def args(self):
        source = self.root / "artifacts"
        source.mkdir()
        (source / "result.txt").write_text("verified artifact")
        return argparse.Namespace(source=source, destination="test-run", remote="gdrive",
                                  config=self.config(), rclone=Path(sys.executable), timeout=10)

    def test_tunnel_route_is_refused_even_if_it_has_an_address(self):
        for route in (drive.Route("Clash", 4, self.route.addresses, self.route.dns),
                      drive.Route("eth0", 4, self.route.addresses, self.route.dns, False)):
            with self.subTest(route=route), self.assertRaises(drive.DriveError):
                route.validate()

    def test_windows_interface_option_uses_correct_byte_order(self):
        for family, level, expected in (
            (socket.AF_INET, socket.IPPROTO_IP, struct.pack("!I", 24)),
            (socket.AF_INET6, socket.IPPROTO_IPV6, struct.pack("=I", 24)),
        ):
            sock = mock.Mock(family=family)
            with mock.patch.object(drive.os, "name", "nt"):
                drive.bind_socket(sock, self.route)
            sock.setsockopt.assert_called_once_with(level, 31, expected)
            sock.bind.assert_called_once()

    def test_fake_ip_and_local_proxy_addresses_are_never_dialed(self):
        dialer = drive.Dialer(self.route, pins={"www.googleapis.com":
                             ["198.18.0.1", "127.0.0.1", "10.0.0.2"]})
        with mock.patch.object(drive.socket, "socket") as factory:
            with self.assertRaises(drive.DriveError):
                dialer.connect("www.googleapis.com")
        factory.assert_not_called()

    def test_dns_never_uses_system_resolver_or_an_http_proxy(self):
        dialer = drive.Dialer(self.route)
        with mock.patch.object(drive, "dns_query", return_value=["198.18.0.2"]) as dns, \
             mock.patch.object(drive.socket, "getaddrinfo", side_effect=AssertionError("system DNS")):
            self.assertEqual(dialer.resolve("www.googleapis.com"), [])
        self.assertEqual(dns.call_count, 2)
        self.assertTrue(all(c.args[0] is self.route for c in dns.call_args_list))

    def test_dns_parser_checks_transaction_and_bounds(self):
        ident = 42
        name = b"\x01x\0"
        question = name + struct.pack("!HH", 1, 1)
        answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton("8.8.8.8")
        message = struct.pack("!6H", ident, 0x8180, 1, 1, 0, 0) + question + answer
        self.assertEqual(drive.parse_dns(message, ident, 1), ["8.8.8.8"])
        for bad in (message[:-1], message[:8], b"\x00\x00" + message[2:]):
            with self.subTest(bad=bad), self.assertRaises(drive.DriveError):
                drive.parse_dns(bad, ident, 1)

    def test_failed_preflight_cannot_launch_rclone_or_read_oauth(self):
        dialer = mock.Mock()
        dialer.probe.return_value = {"ready": False, "proxy_fallback": False}
        with mock.patch.object(drive, "hidden_run") as launch, \
             mock.patch.object(drive, "validate_config") as auth:
            result, code = drive.transfer(argparse.Namespace(), dialer)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "blocked")
        launch.assert_not_called()
        auth.assert_not_called()

    def test_proxy_and_backend_environment_cannot_bypass_gate(self):
        server = argparse.Namespace(secret="local-only-test", server_address=("127.0.0.1", 34567))
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:7890",
                                        "NO_PROXY": "*", "ALL_PROXY": "http://bad.example",
                                        "RCLONE_HTTP_PROXY": "http://bad.example",
                                        "RCLONE_CONFIG_GDRIVE_TYPE": "http",
                                        "RCLONE_NO_CHECK_CERTIFICATE": "true"}):
            env = drive.safe_environment(server)
        self.assertEqual(env["NO_PROXY"], "")
        self.assertEqual(env["no_proxy"], "")
        self.assertNotIn("ALL_PROXY", env)
        self.assertFalse(any(k.upper().startswith("RCLONE_") for k in env))
        self.assertIn("@127.0.0.1:34567", env["HTTPS_PROXY"])

    def test_config_transport_overrides_and_non_drive_backends_are_rejected(self):
        for extra in ("override.http_proxy = http://bad.example\n",
                      "global.no_check_certificate = true\n", "http_proxy = http://bad.example\n"):
            with self.subTest(extra=extra), self.assertRaises(drive.DriveError):
                drive.validate_config(self.config(extra), "gdrive")
        self.config().write_text("[gdrive]\ntype=http\n")
        with self.assertRaises(drive.DriveError):
            drive.validate_config(self.root / "authorized.conf", "gdrive")
        with self.assertRaises(drive.DriveError):
            drive.validate_config(self.config(), "gdrive,override.http_proxy=x")

    def test_artifact_manifest_excludes_secrets_and_does_not_follow_links(self):
        data = self.root / "artifacts"
        data.mkdir()
        for name in ("result.txt", "weights.bin", ".env", "host.pem", "access-token.json"):
            (data / name).write_text("synthetic test content")
        (data / ".ssh").mkdir()
        (data / ".ssh/identity").write_text("synthetic")
        _, accepted, excluded = drive.artifact_plan(data)
        self.assertEqual(accepted, ["result.txt", "weights.bin"])
        self.assertIn(".ssh/", excluded)
        self.assertIn("host.pem", excluded)
        with self.assertRaises(drive.DriveError):
            drive.artifact_plan(data / ".env")
        try:
            (data / "linked").symlink_to(data / "result.txt")
        except OSError:
            return
        self.assertNotIn("linked", drive.artifact_plan(data)[1])

    def test_upload_success_requires_independent_checksum_verification(self):
        args = self.args()
        dialer = mock.Mock(route=self.route)
        dialer.probe.return_value = {"ready": True}
        calls = []
        def run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0 if "copy" in command else 1, b"", b"")
        with mock.patch.object(drive, "hidden_run", side_effect=run):
            result, code = drive.transfer(args, dialer)
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["verification_exit"], 1)
        self.assertIn("--immutable", calls[0][0])
        self.assertIn("--one-way", calls[1][0])
        self.assertTrue(all("--no-check-certificate=false" in c[0] for c in calls))
        self.assertTrue(all(c[1]["env"]["NO_PROXY"] == "" for c in calls))

    def test_existing_remotes_are_not_deleted_by_upload(self):
        args = self.args()
        dialer = mock.Mock(route=self.route)
        dialer.probe.return_value = {"ready": True}
        with mock.patch.object(drive, "hidden_run", return_value=
                               subprocess.CompletedProcess([], 0, b"", b"")) as launch:
            result, code = drive.transfer(args, dialer)
        self.assertEqual((result["status"], code), ("verified", 0))
        for call in launch.call_args_list:
            self.assertNotIn("sync", call.args[0])
            self.assertNotIn("delete", call.args[0])

    def test_real_local_gate_authentication_allowlist_and_data_roundtrip(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        def echo():
            try:
                stream, _ = listener.accept()
                with stream:
                    while True:
                        block = stream.recv(65536)
                        if not block:
                            break
                        stream.sendall(block)
            finally:
                listener.close()
        worker = threading.Thread(target=echo, daemon=True)
        worker.start()
        dialer = mock.Mock()
        dialer.connect.side_effect = lambda *a: socket.create_connection(listener.getsockname(), 3)
        with drive.gate(dialer) as gate:
            def request(target, auth):
                client = socket.create_connection(gate.server_address, 3)
                client.sendall(("CONNECT " + target + " HTTP/1.1\r\nHost: " + target +
                                "\r\nProxy-Authorization: " + auth + "\r\n\r\n").encode())
                header = b""
                while not header.endswith(b"\r\n\r\n"):
                    header += client.recv(1)
                return client, header
            c, header = request("www.googleapis.com:443", "Basic invalid")
            self.assertIn(b"407", header)
            c.close()
            c, header = request("untrusted.example:443", gate.authorization)
            self.assertIn(b"403", header)
            c.close()
            dialer.connect.assert_not_called()
            c, header = request("www.googleapis.com:443", gate.authorization)
            self.assertIn(b"200", header)
            payload = b"public synthetic upload fixture\n" * 1000
            c.sendall(payload)
            received = b""
            while len(received) < len(payload):
                received += c.recv(65536)
            self.assertEqual(received, payload)
            c.close()
        worker.join(timeout=3)
        self.assertEqual(gate.upstream_bytes, len(payload))
        self.assertEqual(gate.downstream_bytes, len(payload))


if __name__ == "__main__":
    unittest.main()
