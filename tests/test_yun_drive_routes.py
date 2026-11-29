"""Google route discovery accepts only original-host TLS proofs and bounded caches."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("route_discovery_tests",ROOT/"scripts/yun_drive_routes.py")
routes=importlib.util.module_from_spec(spec);spec.loader.exec_module(routes)

class RouteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"endpoints.json"
        self.route=argparse.Namespace(name="WLAN",index=24,
            addresses=("192.0.2.4","2001:4860::1234"),dns=("192.0.2.1",))
        self.good="2404:6800:4001:c03::64"

    def proof(self):
        return {"ready":True,"verified":[{"address":self.good}]}

    def test_candidates_are_bounded_and_use_google_service_ranges(self):
        result=routes.candidates(self.route,128)
        self.assertEqual(len(result),128)
        self.assertEqual(len(set(result)),128)
        self.assertTrue(all(routes.google_frontend(a) for a in result))
        self.assertTrue(any(":" in a for a in result))
        self.assertTrue(any(":" not in a for a in result))
        for limit in (0,513):
            with self.assertRaises(ValueError):routes.candidates(self.route,limit)

    def test_third_party_relays_and_fake_ip_are_not_google_frontends(self):
        for address in ("183.56.143.147","198.18.0.1","127.0.0.1","10.0.0.1","8.8.8.8"):
            self.assertFalse(routes.google_frontend(address))

    def test_verified_cache_is_tied_to_route_and_expires(self):
        routes.save_cache(self.route,self.proof(),self.path)
        data=json.loads(self.path.read_text())
        self.assertEqual(routes.load_cache(self.route,self.path),[self.good])
        other=argparse.Namespace(**{**vars(self.route),"index":25})
        self.assertEqual(routes.load_cache(other,self.path),[])
        self.assertEqual(routes.load_cache(self.route,self.path,now=data["created_at"]+routes.TTL),[])
        self.assertEqual(routes.load_cache(self.route,self.path,now=data["created_at"]-1),[])

    def test_failed_discovery_cannot_publish_a_cache(self):
        with self.assertRaises(ValueError):routes.save_cache(self.route,{"ready":False},self.path)
        self.assertFalse(self.path.exists())

    def test_bad_cache_is_ignored_without_proxy_or_secret_fallback(self):
        routes.save_cache(self.route,self.proof(),self.path)
        original=json.loads(self.path.read_text())
        for values in ("not-a-list",["183.56.143.147"],[1],None):
            self.path.write_text(json.dumps({**original,"addresses":values}))
            self.assertEqual(routes.load_cache(self.route,self.path),[])
        self.path.write_text("invalid json")
        self.assertEqual(routes.load_cache(self.route,self.path),[])

    def test_tcp_accept_without_two_tls_api_proofs_is_not_a_ready_route(self):
        fake=mock.MagicMock()
        fake.__enter__.return_value=fake
        with mock.patch.object(routes.socket,"socket",return_value=fake):
            result=routes.discover(self.route,lambda *a:None,
                lambda ip:{"ready":True,"observations":[{"reachable":True,"http_status":200}]},4)
        self.assertFalse(result["ready"])
        self.assertEqual(result["verified"],[])

    def test_original_drive_and_token_endpoint_proofs_are_both_required(self):
        fake=mock.MagicMock();fake.__enter__.return_value=fake
        observations=[{"host":"www.googleapis.com","reachable":True,"http_status":401},
                      {"host":"oauth2.googleapis.com","reachable":True,"http_status":405}]
        with mock.patch.object(routes.socket,"socket",return_value=fake):
            result=routes.discover(self.route,lambda *a:None,
                lambda ip:{"ready":True,"observations":observations},4)
        self.assertTrue(result["ready"])
        self.assertFalse(result["proxy_fallback"])
        self.assertEqual(len(result["verified"]),4)


    def test_private_tool_registry_accepts_only_existing_absolute_executable(self):
        from test_yun_drive import drive
        executable=Path(sys.executable).resolve()
        (Path(self.temp.name)/"tools.json").write_text(json.dumps({"rclone_executable":str(executable)}))
        with mock.patch.object(drive,"PRIVATE_ROOT",Path(self.temp.name)), mock.patch.object(drive.shutil,"which",return_value=None):
            self.assertEqual(drive.rclone_binary(),str(executable))

    def test_malformed_tool_registry_does_not_launch_or_guess(self):
        from test_yun_drive import drive
        for data in ([], {"rclone_executable":["invalid"]}, {"rclone_executable":"relative.exe"}):
            (Path(self.temp.name)/"tools.json").write_text(json.dumps(data))
            with mock.patch.object(drive,"PRIVATE_ROOT",Path(self.temp.name)), mock.patch.object(drive.shutil,"which",return_value=None):
                self.assertIsNone(drive.rclone_binary())

if __name__=="__main__":unittest.main()
