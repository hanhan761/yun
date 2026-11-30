"""Findable archives: cloud/local receipts, safe restores, recoverable failures."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from test_yun_drive import drive

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("archive_test_module", ROOT / "scripts/yun_drive_archive.py")
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)


class ArchivesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "实验结果.txt").write_text("synthetic experiment evidence", encoding="utf-8")
        self.catalog = archive.Catalog(self.root / "catalog")
        self.args = argparse.Namespace(source=self.source, project="组合梁", experiment="四点弯曲",
            machine="3090", tag=["复现实验"], remote="gdrive", destination=self.root / "restored")

    def record(self):
        _, files, _, _ = archive.snapshot(drive, self.source)
        record = archive.prepare_record(self.args, files)
        record.update(archive_folder_id="ArchiveFolder123", data_folder_id="DataFolder123")
        record["manifest_sha256"] = archive.seal(record)
        record["catalog_status"] = "verified"
        return record

    def test_unicode_paths_machine_project_and_filename_are_searchable_offline(self):
        record = self.record()
        self.catalog.save(record)
        for query in ("组合梁", "3090", "实验结果.txt", "复现实验", str(self.source)):
            self.assertEqual(self.catalog.find(query)[0]["id"], record["id"])
        self.assertEqual(self.catalog.find("不存在的实验"), [])

    def test_tampered_paths_case_collisions_and_hashes_are_rejected(self):
        original = self.record()
        for path in ("../escaped.txt", "/escaped", "C:/escaped", "a\\b", "CON.txt", "a//b", "bad|file", "bad?file"):
            record = copy.deepcopy(original)
            record["files"][0]["path"] = path
            record["manifest_sha256"] = archive.seal(record)
            with self.assertRaises(archive.ArchiveError):
                archive.validate(record)
        record = copy.deepcopy(original)
        record["files"].append({**record["files"][0]})
        record["manifest_sha256"] = archive.seal(record)
        with self.assertRaises(archive.ArchiveError):
            archive.validate(record)
        record = copy.deepcopy(original)
        record["files"][0]["sha256"] = "0" * 64
        with self.assertRaises(archive.ArchiveError):
            archive.validate(record)

    def test_snapshot_excludes_google_credentials_and_detects_source_mutation(self):
        for name in ("client_secret_synthetic.json", "service_account.json", ".env", "access-token.json"):
            (self.source / name).write_text("synthetic-secret-fixture")
        base, files, signatures, excluded = archive.snapshot(drive, self.source)
        self.assertEqual([f["path"] for f in files], ["实验结果.txt"])
        self.assertEqual(len(excluded), 4)
        self.assertTrue(archive.unchanged(drive, self.source, base, files, signatures))
        (self.source / "实验结果.txt").write_text("changed")
        self.assertFalse(archive.unchanged(drive, self.source, base, files, signatures))

    def transport(self, fail_index=False):
        t = mock.Mock()
        t.folder_id.side_effect = lambda path: "DataFolder123" if path.endswith("/data") else "ArchiveFolder123"
        def upload(source, destination):
            if fail_index and destination.endswith("/_catalog"):
                raise archive.ArchiveError("synthetic index failure")
            return {"status": "verified", "proxy_fallback": False}
        t.upload.side_effect = upload
        return t

    def test_put_writes_cloud_metadata_and_cloud_catalog_before_verified_receipt(self):
        transport = self.transport()
        result = archive.put(drive, self.args, transport, self.catalog)
        self.assertEqual(result["status"], "archived_verified")
        self.assertEqual(self.catalog.load(result["id"])["catalog_status"], "verified")
        self.assertEqual(transport.upload.call_count, 3)
        self.assertTrue(transport.upload.call_args_list[-1].args[1].endswith("/_catalog"))
        self.assertTrue((self.source / "实验结果.txt").exists())

    def test_catalog_upload_failure_keeps_findable_pending_receipt_and_originals(self):
        with self.assertRaises(archive.ArchiveError):
            archive.put(drive, self.args, self.transport(True), self.catalog)
        found = self.catalog.find("组合梁")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["catalog_status"], "data_verified_catalog_pending")
        self.assertTrue((self.source / "实验结果.txt").is_file())

    def test_changed_source_cannot_publish_a_completed_archive(self):
        transport = self.transport()
        original = transport.upload.side_effect
        def mutate(source, destination):
            result = original(source, destination)
            (self.source / "new-result.txt").write_text("new")
            return result
        transport.upload.side_effect = mutate
        with self.assertRaises(archive.ArchiveError):
            archive.put(drive, self.args, transport, self.catalog)
        self.assertEqual(self.catalog.records(), [])

    def test_restore_uses_stable_folder_id_and_sha256_not_current_cloud_name(self):
        record = self.record()
        self.catalog.save(record)
        transport = mock.Mock()
        def command(argv):
            if "copy" in argv:
                shutil.copyfile(self.source / "实验结果.txt", self.args.destination / "实验结果.txt")
            return b""
        transport.command.side_effect = command
        result = archive.restore(self.args_with_id(record), transport, self.catalog)
        self.assertEqual(result["status"], "restored_verified")
        self.assertTrue(result["sha256_verified"])
        self.assertIn("DataFolder123", transport.command.call_args_list[0].args[0])

    def args_with_id(self, record):
        return argparse.Namespace(**vars(self.args), id=record["id"])

    def test_corrupt_restored_content_is_not_accepted(self):
        record = self.record()
        self.catalog.save(record)
        transport = mock.Mock()
        def command(argv):
            if "copy" in argv:
                (self.args.destination / "实验结果.txt").write_text("corrupt")
            return b""
        transport.command.side_effect = command
        with self.assertRaises(archive.ArchiveError):
            archive.restore(self.args_with_id(record), transport, self.catalog)

    def test_restore_never_overwrites_existing_directory(self):
        record = self.record()
        self.catalog.save(record)
        self.args.destination.mkdir()
        transport = mock.Mock()
        with self.assertRaises(archive.ArchiveError):
            archive.restore(self.args_with_id(record), transport, self.catalog)
        transport.command.assert_not_called()

    def test_lost_local_catalog_can_be_rebuilt_from_cloud_receipts(self):
        record = self.record()
        name = record["id"] + ".json"
        blob = archive.canonical(record)
        transport = mock.Mock()
        def command(argv):
            if "lsjson" in argv:
                return json.dumps([{"Name": name, "IsDir": False, "Size": len(blob)}]).encode()
            destination = Path(argv[argv.index("copy") + 2])
            (destination / name).write_bytes(blob)
            return b""
        transport.command.side_effect = command
        result = archive.pull(self.args, transport, self.catalog)
        self.assertEqual(result["status"], "catalog_recovered")
        self.assertEqual(self.catalog.find("实验结果")[0]["catalog_status"], "recovered_metadata")
        self.assertTrue((self.catalog.root / "index.html").exists())

    def test_conflicting_record_never_overwrites_and_bad_neighbor_does_not_hide_good_entry(self):
        record = self.record()
        self.catalog.save(record)
        changed = copy.deepcopy(record)
        changed["project"] = "different"
        changed["manifest_sha256"] = archive.seal(changed)
        with self.assertRaises(archive.ArchiveError):
            self.catalog.save(changed)
        (self.catalog.root / "broken.json").write_text("invalid")
        self.assertEqual(len(self.catalog.find("组合梁")), 1)
        page = self.catalog.render().read_text(encoding="utf-8")
        self.assertIn("清单损坏", page)
        self.assertEqual(self.catalog.load(record["id"])["project"], "组合梁")

    def test_catalog_escapes_markup_and_pointer_cannot_overwrite_source(self):
        self.args.project = '<script>alert("synthetic")</script>'
        record = self.record()
        self.catalog.save(record)
        page = self.catalog.render().read_text(encoding="utf-8")
        self.assertNotIn(self.args.project, page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("https://drive.google.com/drive/folders/ArchiveFolder123", page)
        pointer = archive.write_pointer(self.catalog, record["id"], self.source)
        self.assertTrue(Path(pointer["path"]).exists())
        with self.assertRaises(FileExistsError):
            archive.write_pointer(self.catalog, record["id"], self.source)
        self.assertTrue((self.source / "实验结果.txt").exists())


    def test_folder_identity_uses_parent_entries_and_refuses_duplicate_names(self):
        transport = object.__new__(archive.Transport)
        transport.args = argparse.Namespace(remote="gdrive")
        entry = {"Name": "batch", "IsDir": True, "ID": "StableFolder123"}
        transport.command = mock.Mock(return_value=json.dumps([entry]).encode())
        self.assertEqual(transport.folder_id("YunArchives/project/batch"), "StableFolder123")
        transport.command.return_value = json.dumps([entry, entry]).encode()
        with self.assertRaises(archive.ArchiveError):
            transport.folder_id("YunArchives/project/batch")


    def test_local_machine_alias_and_explicit_browser_open_remain_offline(self):
        self.args.machine = "local"
        record = self.record()
        self.catalog.save(record)
        self.assertEqual(len(self.catalog.find("本机 实验结果")), 1)
        import contextlib, io
        with mock.patch("webbrowser.open") as browser, contextlib.redirect_stdout(io.StringIO()):
            code = archive.main(["index", "--catalog", str(self.catalog.root)], drive)
            self.assertEqual(code, 0)
            browser.assert_not_called()
            code = archive.main(["index", "--catalog", str(self.catalog.root), "--open"], drive)
            self.assertEqual(code, 0)
            browser.assert_called_once()


    def test_single_file_restore_does_not_fetch_other_archive_files(self):
        (self.source / "other.txt").write_text("other synthetic data")
        record = self.record()
        self.catalog.save(record)
        args = self.args_with_id(record)
        args.file = ["实验结果.txt"]
        transport = mock.Mock()
        def command(argv):
            if "copy" in argv:
                names = Path(argv[argv.index("--files-from-raw") + 1]).read_text(encoding="utf-8")
                self.assertEqual(names, "实验结果.txt\n")
                shutil.copyfile(self.source / "实验结果.txt", args.destination / "实验结果.txt")
            return b""
        transport.command.side_effect = command
        result = archive.restore(args, transport, self.catalog)
        self.assertEqual(result["files"], 1)
        self.assertFalse(result["complete_archive"])
        self.assertFalse((args.destination / "other.txt").exists())

    def test_search_reports_exact_file_without_dumping_full_archive(self):
        (self.source / "other.txt").write_text("other synthetic data")
        record = self.record()
        result = archive.search_summary(record, "3090 实验结果.txt")
        self.assertEqual(result["files"], 2)
        self.assertEqual([f["path"] for f in result["matching_files"]], ["实验结果.txt"])

    def test_handoff_roundtrip_into_empty_catalog_needs_no_chat_or_old_index(self):
        self.args.purpose = "重绘荷载位移曲线"
        self.args.run_id = "job-731"
        self.args.source_version = "synthetic-commit-42"
        record = self.record()
        packet = self.root / "packet"
        exported = archive.export_handoff(record, packet)
        fresh = archive.Catalog(self.root / "fresh-agent")
        imported = archive.import_handoff(fresh, exported["manifest"])
        self.assertFalse(imported["network_used"])
        for query in ("job-731", "重绘荷载", "synthetic-commit-42", "实验结果.txt"):
            self.assertEqual(fresh.find(query)[0]["id"], record["id"])
        self.assertEqual(fresh.load(record["id"])["catalog_status"], "recovered_metadata")
        self.assertEqual(fresh.load(record["id"])["data_folder_id"], "DataFolder123")
        text = (packet / "HANDOFF.txt").read_text(encoding="utf-8")
        self.assertIn("unknown", text)
        self.assertIn("不证明", text)
        self.assertNotIn("catalog_status", json.loads((packet / "handoff.json").read_text(encoding="utf-8"))["archive"])
        self.assertIn("job-731", fresh.render().read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            archive.export_handoff(record, packet)

    def test_handoff_rejects_tampered_and_conflicting_receipts(self):
        record = self.record()
        packet = self.root / "packet"
        exported = archive.export_handoff(record, packet)
        manifest = Path(exported["manifest"])
        capsule = json.loads(manifest.read_text(encoding="utf-8"))
        capsule["archive"]["data_folder_id"] = "ChangedFolder123"
        manifest.write_bytes(archive.canonical(capsule))
        with self.assertRaises(archive.ArchiveError):
            archive.import_handoff(self.catalog, manifest)
        self.assertEqual(self.catalog.records(), [])
        capsule["archive"]["manifest_sha256"] = archive.seal(capsule["archive"])
        manifest.write_bytes(archive.canonical(capsule))
        self.catalog.save(record)
        with self.assertRaises(archive.ArchiveError):
            archive.import_handoff(self.catalog, manifest)
        self.assertEqual(self.catalog.load(record["id"])["data_folder_id"], "DataFolder123")

    def test_flat_legacy_manifest_import_preserves_unknown_scientific_state(self):
        record = self.record()
        for field in archive.CONTEXT_FIELDS:
            record.pop(field, None)
        record["manifest_sha256"] = archive.seal(record)
        manifest = self.root / "archive.json"
        manifest.write_bytes(archive.canonical(record))
        archive.import_handoff(self.catalog, manifest)
        loaded = self.catalog.load(record["id"])
        self.assertEqual(archive.search_summary(loaded, "")["result_state"], "unknown")
        self.assertIn("unknown", archive.pointer_text(loaded))

    def test_invalid_scientific_state_blocks_before_any_upload(self):
        self.args.result_state = "uploaded_therefore_scientifically_correct"
        transport = self.transport()
        with self.assertRaises(archive.ArchiveError):
            archive.put(drive, self.args, transport, self.catalog)
        transport.upload.assert_not_called()
        self.args.result_state = "unknown"
        self.args.purpose = "two\nlines"
        with self.assertRaises(archive.ArchiveError):
            archive.put(drive, self.args, transport, self.catalog)
        transport.upload.assert_not_called()

    def test_put_automatically_publishes_cloud_and_local_handoff_packets(self):
        transport = self.transport()
        original = transport.upload.side_effect
        published = {}
        def capture(source, destination):
            if not destination.endswith(("/data", "/_catalog")):
                for path in Path(source).iterdir():
                    published[path.name] = path.read_bytes()
            return original(source, destination)
        transport.upload.side_effect = capture
        result = archive.put(drive, self.args, transport, self.catalog)
        self.assertEqual(set(published), {"archive.json", "README.txt", "HANDOFF.txt", "handoff.json"})
        manifest = Path(result["handoff"]["manifest"])
        self.assertTrue(manifest.is_file())
        self.assertEqual(manifest.read_bytes(), published["handoff.json"])
        self.assertEqual(json.loads(published["handoff.json"])["archive"]["id"], result["id"])


if __name__ == "__main__":
    unittest.main()
