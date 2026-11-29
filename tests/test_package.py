"""Offline tests for the package boundary, never imports yun operational code."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

module_path = Path(__file__).resolve().parents[1] / "scripts" / "check_package.py"
spec = importlib.util.spec_from_file_location("yun_package_check", module_path)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class PackageBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="yun-package-check-")
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        (self.root / "SKILL.md").write_text("# example", encoding="utf-8")
        self.manifest()

    def manifest(self, extra=()):
        (self.root / "package-files.json").write_text(
            json.dumps({"version": 1, "files": ["SKILL.md", "package-files.json", *extra]}),
            encoding="utf-8",
        )

    def test_valid_and_unlisted_private_tree_is_never_read(self):
        (self.root / ".env").write_text("test-only-placeholder", encoding="utf-8")
        (self.root / "run-state").mkdir()
        (self.root / "run-state" / "private.json").write_text("{}", encoding="utf-8")
        original = Path.read_bytes

        def only_approved(path):
            self.assertIn(path.name, {"SKILL.md", "package-files.json"})
            return original(path)

        with mock.patch.object(Path, "read_bytes", only_approved):
            result = checker.audit(self.root)
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["included_count"], 2)
        self.assertEqual({x["path"] for x in result["excluded"]}, {".env", "run-state/"})

    def test_parent_escape_is_rejected(self):
        self.manifest(["../outside.py"])
        self.assertEqual(checker.audit(self.root)["status"], "invalid")

    def test_windows_private_aliases_are_rejected(self):
        for entry in (".ENV", "TARGETS.JSON", "targets.json.", "NUL", "C:/outside.py", "safe/../outside.py"):
            with self.subTest(entry=entry):
                self.manifest([entry])
                self.assertEqual(checker.audit(self.root)["status"], "invalid")

    def test_missing_file_is_not_silently_dropped(self):
        self.manifest(["scripts/missing.py"])
        result = checker.audit(self.root)
        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any(e.get("path") == "scripts/missing.py" for e in result["errors"]))

    def test_case_collision_is_rejected(self):
        self.manifest(["skill.md"])
        self.assertEqual(checker.audit(self.root)["status"], "invalid")

    def test_symlink_cannot_expand_scope(self):
        try:
            os.symlink(self.root / "SKILL.md", self.root / "alias.md")
        except (OSError, NotImplementedError):
            self.skipTest("filesystem account does not permit creating symlinks")
        self.manifest(["alias.md"])
        self.assertEqual(checker.audit(self.root)["status"], "invalid")

    def test_staging_requires_clean_tree_when_requested(self):
        (self.root / "unlisted.txt").write_text("not a package file", encoding="utf-8")
        with mock.patch("sys.argv", ["check_package", "--root", str(self.root), "--require-clean"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(checker.main(), 2)
        with mock.patch("sys.argv", ["check_package", "--root", str(self.root)]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(checker.main(), 0)

    def test_hash_tracks_actual_source_bytes(self):
        first = checker.audit(self.root)
        (self.root / "SKILL.md").write_text("# changed", encoding="utf-8")
        second = checker.audit(self.root)
        before = next(x["sha256"] for x in first["included"] if x["path"] == "SKILL.md")
        after = next(x["sha256"] for x in second["included"] if x["path"] == "SKILL.md")
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
