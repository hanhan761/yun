"""OAuth uses local consent, state/PKCE and a direct-only token exchange."""
import argparse
import configparser
import http.client
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("drive_auth_tests", ROOT / "scripts/yun_drive_auth.py")
auth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth)

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.client = {"client_id": "synthetic-test-123.apps.googleusercontent.com", "client_secret": "synthetic-secret"}
        self.token = {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "expires_in": 3600}

    def test_only_desktop_client_is_accepted(self):
        path = self.path / "client.json"
        for kind in ("web", "service_account"):
            path.write_text(json.dumps({kind: self.client}))
            with self.assertRaises(auth.AuthorizationError):
                auth.desktop_client(path)
        path.write_text(json.dumps({"installed": self.client}))
        self.assertEqual(auth.desktop_client(path), self.client)

    def test_callback_requires_exact_state_and_is_single_use(self):
        server, received = auth.callback_server("synthetic-state")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def get(query):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
                conn.request("GET", "/callback?" + query)
                response = conn.getresponse()
                result = response.status, response.read()
                conn.close()
                return result
            self.assertEqual(get("state=wrong&code=synthetic-code")[0], 400)
            self.assertTrue(received.empty())
            status, body = get("state=synthetic-state&code=synthetic-code")
            self.assertEqual(status, 200)
            self.assertNotIn(b"synthetic-code", body)
            self.assertEqual(received.get_nowait(), {"code": "synthetic-code"})
            self.assertEqual(get("state=synthetic-state&code=other")[0], 409)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)

    def test_browser_never_opens_without_exception_or_verified_route(self):
        args = argparse.Namespace(allow_browser_proxy=False, timeout=60)
        dialer = mock.Mock()
        with mock.patch.object(auth.webbrowser, "open") as browser:
            with self.assertRaises(auth.AuthorizationError):
                auth.authorize(args, dialer, mock.Mock(), mock.Mock())
            dialer.probe.assert_not_called()
            args.allow_browser_proxy = True
            dialer.probe.return_value = {"ready": False}
            with self.assertRaises(auth.AuthorizationError):
                auth.authorize(args, dialer, mock.Mock(), mock.Mock())
            browser.assert_not_called()

    def test_config_secret_is_stdin_only_and_existing_config_is_preserved(self):
        path = self.path / "rclone.conf"
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"synthetic-obscured\n", b""))
        auth.save_config(path, "gdrive", self.client, self.token, "rclone.exe", runner)
        command = runner.call_args.args[0]
        self.assertEqual(command, ["rclone.exe", "obscure", "-"])
        self.assertEqual(runner.call_args.kwargs["input"], b"synthetic-secret")
        text = path.read_text()
        self.assertNotIn("synthetic-secret", text)
        parser = configparser.ConfigParser()
        parser.read_string(text)
        self.assertEqual(parser["gdrive"]["scope"], "drive.file")
        self.assertEqual(json.loads(parser["gdrive"]["token"])["refresh_token"], "synthetic-refresh")
        with self.assertRaises(auth.AuthorizationError):
            auth.save_config(path, "gdrive", self.client, self.token, "rclone.exe", runner)
        self.assertEqual(path.read_text(), text)
        self.assertEqual(runner.call_count, 1)

    def test_invalid_lifetime_does_not_write_config(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"synthetic-obscured", b""))
        for lifetime in (0, 86401, True, "3600"):
            path = self.path / "invalid.conf"
            with self.assertRaises(auth.AuthorizationError):
                auth.save_config(path, "gdrive", self.client, {**self.token, "expires_in": lifetime}, "rclone.exe", runner)
            self.assertFalse(path.exists())

if __name__ == "__main__":
    unittest.main()
