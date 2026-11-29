"""The unified entrypoint preserves targets, exit status and process isolation."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

path = Path(__file__).resolve().parents[1] / "scripts/yun.py"
spec = importlib.util.spec_from_file_location("yun_unified_entry", path)
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class EntryTests(unittest.TestCase):
    def test_unknown_capability_cannot_dispatch(self):
        with mock.patch.object(entry.runpy, "run_path") as backend, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(entry.main(["unknown", "workstation"]), 2)
        backend.assert_not_called()

    def test_selected_machine_arguments_and_backend_exit_are_preserved(self):
        previous_argv = sys.argv
        previous_popen = entry.subprocess.Popen
        before = os.environ.get("YUN_ENTRY_TEST_SCOPE")
        def backend(path, run_name):
            self.assertEqual(Path(path).name, "yunctl.py")
            self.assertEqual(sys.argv[1:], ["probe", "workstation"])
            self.assertEqual(os.environ["YUN_ENTRY_TEST_SCOPE"], "temporary")
            raise SystemExit(7)
        with mock.patch.object(entry, "windows_runtime", return_value={"YUN_ENTRY_TEST_SCOPE": "temporary"}), \
             mock.patch.object(entry.runpy, "run_path", side_effect=backend):
            self.assertEqual(entry.main(["machine", "probe", "workstation"]), 7)
        self.assertIs(sys.argv, previous_argv)
        self.assertIs(entry.subprocess.Popen, previous_popen)
        self.assertEqual(os.environ.get("YUN_ENTRY_TEST_SCOPE"), before)

    def test_backend_exception_does_not_leave_global_hooks_or_environment(self):
        previous_popen, previous_path = entry.subprocess.Popen, list(sys.path)
        with mock.patch.object(entry, "windows_runtime", return_value={}), \
             mock.patch.object(entry.runpy, "run_path", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                entry.main(["drive", "doctor"])
        self.assertIs(entry.subprocess.Popen, previous_popen)
        self.assertEqual(sys.path, previous_path)


if __name__ == "__main__":
    unittest.main()
