"""Behavior tests for the thin HQ adapter; no network, GPUs, or scientific jobs."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "scripts" / "yun_queue.py"
module_spec = importlib.util.spec_from_file_location("yun_queue", SOURCE)
queue = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(queue)

def contract():
    place = {"target": "linux-new", "cwd": "/srv/releases/pinned",
             "argv": ["/usr/bin/python3", "/srv/releases/pinned/main.py", "a b;$(echo unsafe)"],
             "output_root": "/srv/runs/case", "release_manifest": "/srv/releases/pinned/release.json",
             "release_sha256": "a" * 64}
    return {"schema_version": 1, "name": "Unicode 中文 batch 🧪",
            "tasks": [{"id": "A", "cpus": 3, "mem_mib": 8192, "gpus": 1,
                       "min_vram_mib": 16000, "priority": 10,
                       "placements": [place, dict(place, target="workstation", cwd="/other/release")]},
                      {"id": "B", "cpus": 2, "mem_mib": 1024, "gpus": 0, "deps": ["A"],
                       "placements": [dict(place)]}]}

class QueueTests(unittest.TestCase):
    def test_protected_gpu_rejects_legacy_and_classified_cpu_requests(self):
        # HQ matches every requested resource by name. Omitting the legacy host
        # resource is essential: CPU work submitted BEFORE migration is protected too.
        from contextlib import redirect_stdout
        import io
        capture = io.StringIO()
        with redirect_stdout(capture):
            self.assertEqual(queue.main(["worker-args", "linux-new", "--cpus", "[[0,1]]",
                             "--mem-mib", "8192", "--gpus", "0", "--vram-mib", "24576",
                             "--worker-class", "gpu"]), 0)
        worker = json.loads(capture.getvalue())
        offered = {entry.split("=", 2)[1] for entry in worker if entry.startswith("--resource=")}
        offered.add("cpus")
        spec = contract()
        legacy = tomllib.loads(queue.compile_job(spec))["task"]
        for task in spec["tasks"]:
            task["worker_class"] = "gpu" if task["gpus"] else "cpu"
        classified = tomllib.loads(queue.compile_job(spec))["task"]
        required = lambda t: set(t["request"][0]["resources"])
        self.assertTrue(required(classified[0]) <= offered)
        self.assertFalse(required(classified[1]) <= offered)
        self.assertFalse(required(legacy[1]) <= offered)
        self.assertFalse(required(legacy[0]) <= offered)
        self.assertNotIn(queue.host_resource("linux-new"), offered)

    def test_protected_cpu_drains_legacy_cpu_but_cannot_take_gpu_work(self):
        from contextlib import redirect_stdout
        import io
        capture = io.StringIO()
        with redirect_stdout(capture):
            self.assertEqual(queue.main(["worker-args", "linux-new", "--cpus", "[[2,3]]",
                             "--mem-mib", "8192", "--worker-class", "cpu"]), 0)
        offered = {entry.split("=", 2)[1] for entry in json.loads(capture.getvalue())
                   if entry.startswith("--resource=")}
        offered.add("cpus")
        spec = contract()
        legacy = tomllib.loads(queue.compile_job(spec))["task"]
        for task in spec["tasks"]:
            task["worker_class"] = "gpu" if task["gpus"] else "cpu"
        classified = tomllib.loads(queue.compile_job(spec))["task"]
        required = lambda t: set(t["request"][0]["resources"])
        self.assertTrue(required(legacy[1]) <= offered)
        self.assertTrue(required(classified[1]) <= offered)
        self.assertFalse(required(legacy[0]) <= offered)
        self.assertFalse(required(classified[0]) <= offered)

    def test_mismatched_classes_fail_before_submission_or_worker_start(self):
        from contextlib import redirect_stderr
        import io
        for index, value in ((0, "cpu"), (1, "gpu"), (0, "auto"), (0, None), (1, False)):
            spec = contract(); spec["tasks"][index]["worker_class"] = value
            with self.assertRaises(ValueError):
                queue.compile_job(spec)
        for flags in (["--worker-class", "gpu"],
                      ["--worker-class", "cpu", "--gpus", "0", "--vram-mib", "24576"]):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(queue.main(["worker-args", "node", "--cpus", "[[0,1]]",
                                           "--mem-mib", "8192", *flags]), 2)

    def test_disconnect_restart_policy_is_explicit_and_validated(self):
        for value in (1, 5, "never-restart", "unlimited"):
            spec = contract(); spec["tasks"][0]["crash_limit"] = value
            self.assertEqual(tomllib.loads(queue.compile_job(spec))["task"][0]["crash_limit"], value)
        for value in (0, -1, True, "guess"):
            spec = contract(); spec["tasks"][0]["crash_limit"] = value
            with self.assertRaises(ValueError): queue.compile_job(spec)

    def test_toml_preserves_argv_unicode_and_placement_alternatives(self):
        spec = contract()
        doc = tomllib.loads(queue.compile_job(spec))
        self.assertEqual(len(doc["task"]), 2)
        task = doc["task"][0]
        self.assertEqual(task["cwd"], "/tmp")
        self.assertTrue(task["stdout"].startswith("/tmp/yun-hq-"))
        self.assertTrue(task["stderr"].startswith("/tmp/yun-hq-"))
        self.assertEqual(len(task["request"]), 2)
        self.assertEqual(json.loads(task["command"][3]), spec["tasks"][0])
        self.assertEqual(task["command"][:2], ["/usr/bin/python3", "-c"])
        self.assertEqual(task["request"][0]["resources"]["gpuMemoryMiB"], 16000)
        self.assertNotEqual(queue.host_resource("linux-new"), queue.host_resource("workstation"))
        self.assertNotIn("-", queue.host_resource("linux-new"))
        self.assertEqual(doc["task"][1]["deps"], [0])
        self.assertNotIn("gpus/nvidia", doc["task"][1]["request"][0]["resources"])

    def test_invalid_resource_and_graph_contracts_fail_before_submission(self):
        for mutate in [
            lambda s: s["tasks"][0].update(cpus=0),
            lambda s: s["tasks"][0].update(cpus=True),
            lambda s: s["tasks"][0].update(gpus=2),
            lambda s: s["tasks"][0].update(min_vram_mib=0),
            lambda s: s["tasks"][0].update(deps=["B"]),
            lambda s: s["tasks"][1].update(deps=["unknown"]),
            lambda s: s["tasks"][1].update(id="A"),
            lambda s: s["tasks"][0]["placements"][0].update(argv="bash -c arbitrary"),
            lambda s: s["tasks"][0]["placements"][0].update(cwd="relative"),
            lambda s: s["tasks"][0]["placements"][0].update(release_sha256="bad"),
            lambda s: s["tasks"][0].update(placements=[]),
            lambda s: s["tasks"][0]["placements"][1].update(target="linux-new"),
        ]:
            with self.subTest(mutation=mutate):
                spec = contract()
                mutate(spec)
                with self.assertRaises(ValueError):
                    queue.compile_job(spec)

    def test_cpu_task_cannot_hide_a_gpu_memory_request(self):
        spec = contract()
        spec["tasks"][1]["min_vram_mib"] = 100
        with self.assertRaises(ValueError):
            queue.compile_job(spec)

    def test_compiler_is_deterministic(self):
        spec = contract()
        self.assertEqual(queue.compile_job(spec), queue.compile_job(copy.deepcopy(spec)))
        self.assertNotEqual(queue.compile_job(spec), queue.compile_job(dict(spec, name="changed")))

    def test_worker_cpu_gpu_budgets_are_separate(self):
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        cpu = subprocess.run([sys.executable, "-B", str(SOURCE), "worker-args", "cpu-node",
                              "--cpus", "[[20,21]]", "--mem-mib", "8192"],
                             capture_output=True, text=True, **flags)
        self.assertEqual(cpu.returncode, 0, cpu.stderr)
        args = json.loads(cpu.stdout)
        self.assertIn("--detect-resources=none", args)
        self.assertFalse(any("gpus/nvidia" in a for a in args))
        gpu = subprocess.run([sys.executable, "-B", str(SOURCE), "worker-args", "gpu-node",
                              "--cpus", "[[22,23]]", "--mem-mib", "16384",
                              "--gpus", "0", "--vram-mib", "24576"],
                             capture_output=True, text=True, **flags)
        self.assertEqual(gpu.returncode, 0, gpu.stderr)
        self.assertIn("--resource=gpus/nvidia=[0]", json.loads(gpu.stdout))
        self.assertIn("--resource=gpuMemoryMiB=sum(24576)", json.loads(gpu.stdout))


class RemoteEntryTests(unittest.TestCase):
    def test_dispatch_uses_registered_transport_probe_upload_then_pinned_exec(self):
        import argparse
        import types
        from unittest import mock
        calls = []
        fake = types.SimpleNamespace(
            YunError=type("YunError", (RuntimeError,), {}),
            verify_target=lambda target: {"platform": "linux"},
            require_role=lambda target, role: calls.append(("role", role)),
            require_protected_confirmation=lambda *args: calls.append(("confirm", args[-1])),
            cmd_probe=lambda args: calls.append(("probe", args.target)) or 0,
            cmd_upload=lambda args: calls.append(("upload", json.loads(Path(args.local).read_text()))) or 0,
            cmd_exec=lambda args: calls.append(("exec", args)) or 0)
        with tempfile.TemporaryDirectory() as tmp:
            pool = Path(tmp) / "pool.json"
            pool.write_text(json.dumps({"coordinator": "worker-one", "adapter": "/srv/yun_queue.py",
                "adapter_sha256": "b"*64, "hq": "/srv/hq",
                "server_dir": "/private/hq", "spool": "/private/hq/spool"}))
            args = argparse.Namespace(pool=pool, confirm_target="worker-one")
            with mock.patch.dict(sys.modules, {"yunctl": fake}):
                self.assertEqual(queue.remote_entry(args, contract()), 0)
                self.assertEqual([c[0] for c in calls], ["role", "confirm", "probe", "upload", "exec"])
                execute = calls[-1][1]
                self.assertTrue(execute.write)
                self.assertIn("b"*64, execute.remote_command)
                self.assertIn("submit", execute.remote_command)
                self.assertEqual(calls[-2][1], contract())
                calls.clear()
                self.assertEqual(queue.remote_entry(args), 0)
                self.assertEqual([c[0] for c in calls], ["role", "probe", "exec"])
                self.assertTrue(calls[-1][1].read_only)
                self.assertFalse(calls[-1][1].write)

    def test_unknown_fields_do_not_silently_remove_task_requirements(self):
        spec = contract()
        spec["tasks"][0]["time_limit"] = "1h"
        with self.assertRaises(ValueError):
            queue.compile_job(spec)

if __name__ == "__main__":
    unittest.main()
