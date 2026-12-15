"""An independently produced manifest must match the wire format of the online verifier."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/review_tree.py"
tool = runpy.run_path(str(ROOT / "bin/weedduet"))


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scope = "/archive/2026"
        (self.root / "file").write_bytes(b"\n\x00")
        (self.root / "empty").mkdir()
        (self.root / "nonempty").mkdir()
        (self.root / "nonempty" / "name #1").write_bytes(b"")

    def cli(self, *args, path=None):
        return subprocess.run(
            [sys.executable, str(EXAMPLE), str(self.root), "--path", path or self.scope, *args],
            timeout=5,
            capture_output=True,
            text=True,
        )

    def test_hash_binds_scope_empty_directories_empty_files_names_and_bytes(self):
        for root in (self.scope, "/", "/문서/"):
            with self.subTest(root=root):
                p = self.cli("--max-bytes", "2", "--min-files", "2", path=root)
                self.assertEqual(p.returncode, 0, p.stderr)
                result = json.loads(p.stdout)
                self.assertEqual((result["files"], result["directories"], result["bytes"]), (2, 2, 2))
                prefix = root.rstrip("/")
                tree = {
                    prefix + "/empty": ("dir", 0, "", ""),
                    prefix + "/file": ("file", 2, "", ""),
                    prefix + "/nonempty": ("dir", 0, "", ""),
                    prefix + "/nonempty/name #1": ("file", 0, "", ""),
                }
                hashes = {
                    prefix + "/file": hashlib.sha256(b"\n\x00").hexdigest(),
                    prefix + "/nonempty/name #1": hashlib.sha256(b"").hexdigest(),
                }
                self.assertEqual(result["tree_sha256"], tool["tree_digest"](root, tree, hashes))
                self.assertNotIn("name #1", p.stdout)

    def test_exactly_matches_an_independent_two_writer_receipt_set(self):
        receipts = runpy.run_path(str(ROOT / "test/file_receipts.py"))
        self.root = self.root / "t11"
        self.root.mkdir()
        for name, body in receipts["expected"]("t11"):
            (self.root / name).write_text(body)
        result = self.cli(path="/t11")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tree_sha256"], receipts["reviewed_digest"]("t11"))

    def test_missing_and_oversize_directories_cannot_issue_a_digest(self):
        for options in (("--max-bytes", "1"), ("--min-files", "3"), ("--min-files", "-1")):
            result = self.cli(*options)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")

    def test_rejects_system_scopes_and_invalid_prefixes(self):
        for scope in ("relative", "/../foo", "//", "/x//y", "/topics/.system/x", "/.weedduet"):
            with self.subTest(scope=scope):
                result = self.cli(path=scope)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
        (self.root / ".weedduet").mkdir()
        self.assertNotEqual(self.cli(path="/").returncode, 0)

    def test_rejects_links_and_special_files_without_opening_a_pipe(self):
        link = self.root / "extra"
        for target in (self.root / "empty", self.root / "file"):
            link.symlink_to(target)
            self.assertNotEqual(self.cli().returncode, 0)
            link.unlink()
        os.mkfifo(link)
        self.assertNotEqual(self.cli().returncode, 0)
        self.root = self.root / "link"
        self.root.symlink_to(self.root.parent / "nonempty")
        self.assertNotEqual(self.cli().returncode, 0)

    def test_a_change_after_read_invalidates_the_digest(self):
        example = runpy.run_path(str(EXAMPLE))
        read = os.read

        def mutate(fd, count):
            payload = read(fd, count)
            if payload:
                (self.root / "file").write_bytes(b"changed")
            return payload

        with (
            mock.patch.object(os, "read", side_effect=mutate),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            example["review"](self.root, self.scope, 1, 1024)


if __name__ == "__main__":
    unittest.main()
