#!/usr/bin/env python3
"""Offline, read-only package boundary check. Never imports operational helpers."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys

BLOCKED_NAMES = {
    "__pycache__", ".pytest_cache", ".ruff_cache", ".git", ".tmp", ".codex_run",
    ".yun", "results", "reports", "secrets", "private", "local", ".venv", "venv",
    "targets.json", "$resultDir", "%SystemDrive%",
}
BLOCKED_SUFFIXES = {".pem", ".key", ".pub", ".pyc", ".pyo", ".log", ".sqlite3", ".db", ".bak"}


def safe_parts(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        raise ValueError("file entry must be a relative POSIX path")
    item = PurePosixPath(value)
    if item.is_absolute() or str(item) != value or any(part in {".", "..", ""} for part in item.parts):
        raise ValueError("file entry has an unsafe or noncanonical path")
    for part in item.parts:
        if part.rstrip(" .") != part or part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *["COM" + str(i) for i in range(1, 10)], *["LPT" + str(i) for i in range(1, 10)]}:
            raise ValueError("file entry is a noncanonical Windows filename")
        if (part.casefold() in {name.casefold() for name in BLOCKED_NAMES}
                or part.casefold().startswith((".env", "id_rsa", "id_ed25519", "known_hosts"))
                or part.startswith("$") or "%" in part or part.startswith("=")):
            raise ValueError("file entry names runtime or private material")
    if item.suffix.lower() in BLOCKED_SUFFIXES:
        raise ValueError("file entry has a private/runtime suffix")
    return item.parts


def audit(root):
    root = Path(root).absolute()
    manifest_path = root / "package-files.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        return {"status": "invalid", "errors": ["package-files.json must be a regular file"]}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]
        if manifest.get("version") != 1 or not isinstance(files, list) or not files:
            raise ValueError("version 1 and a nonempty files list are required")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "invalid", "errors": ["invalid package manifest: " + str(error)]}

    errors, included, prefixes, seen = [], [], set(), set()
    for entry in files:
        try:
            parts = safe_parts(entry)
            folded = entry.casefold()
            if folded in seen:
                raise ValueError("duplicate or case-colliding entry")
            seen.add(folded)
            current = root
            for part in parts:
                current = current / part
                if current.is_symlink() or getattr(current.lstat(), "st_file_attributes", 0) & 1024:
                    raise ValueError("symlinks are not package files")
            if not current.is_file():
                raise ValueError("listed regular file is missing")
            # Only explicitly listed files are opened. Excluded trees are not read.
            digest = hashlib.sha256(current.read_bytes()).hexdigest()
            included.append({"path": entry, "sha256": digest, "bytes": current.stat().st_size})
            for index in range(1, len(parts)):
                prefixes.add("/".join(parts[:index]))
        except (OSError, ValueError) as error:
            errors.append({"path": entry, "reason": str(error)})

    expected = {item["path"] for item in included}
    for required in ("SKILL.md", "package-files.json"):
        if required not in expected:
            errors.append({"path": required, "reason": "required package entry missing"})

    excluded = []

    def inventory(directory, prefix=""):
        # Recurse only into directories that contain approved files.
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.name.casefold())
        except OSError as error:
            errors.append({"path": prefix or ".", "reason": type(error).__name__})
            return
        for entry in entries:
            relative = prefix + entry.name
            if entry.is_symlink():
                excluded.append({"path": relative, "kind": "symlink"})
            elif entry.is_dir(follow_symlinks=False):
                if relative in prefixes:
                    inventory(Path(directory) / entry.name, relative + "/")
                else:
                    excluded.append({"path": relative + "/", "kind": "directory"})
            elif relative not in expected:
                excluded.append({"path": relative, "kind": "file"})

    inventory(root)
    return {
        "status": "invalid" if errors else "valid",
        "scope": "explicit manifest only; no network, copying, deletion, or secret-content audit",
        "root": str(root), "included_count": len(included),
        "included": included, "excluded": excluded, "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--require-clean", action="store_true",
                        help="also reject unlisted entries, for a prepared package staging directory")
    args = parser.parse_args()
    result = audit(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result["status"] != "valid" or (args.require_clean and result.get("excluded")) else 0


if __name__ == "__main__":
    sys.exit(main())
