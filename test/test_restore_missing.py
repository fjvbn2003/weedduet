"""Restore only reviewed, missing files. Exercise the CLI against real loopback HTTP."""

import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

CLI = Path(__file__).resolve().parents[1] / "bin/weedduet"


def digest(files, root="/scope"):
    rows = [["root", root]]
    for name, value in sorted(files.items()):
        rows.append(["file", root + "/" + name, len(value), hashlib.sha256(value).hexdigest()])
    data = "weedduet-tree-v1\n" + "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


class Filer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def key(self):
        return unquote(urlsplit(self.path).path).rsplit("/", 1)[1]

    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        target = self.server
        if self.path.startswith("/scope/?"):
            if target.missing_dir:
                self.reply(404)
                return
            # Keep the chunk label stable even when the actual bytes change.
            rows = [
                {"FullPath": "/scope/" + key, "FileSize": len(value), "chunks": [{"e_tag": "same"}]}
                for key, value in sorted(target.files.items())
            ]
            listing = dict(
                Path="/scope",
                Entries=rows,
                EmptyFolder=not rows,
                ShouldDisplayLoadMore=False,
                LastFileName=max(target.files, default=""),
            )
            self.reply(200, json.dumps(listing).encode())
            return
        target.reads += 1
        payload = target.files.get(self.key())
        if target.reads == 2 and target.changed is not None:
            payload = target.changed
        self.reply(404 if payload is None else 200, payload or b"")

    def do_HEAD(self):
        if self.server.appears:
            self.server.files[self.key()] = b"external"
        self.reply(200 if self.key() in self.server.files else self.server.absent_status)

    def do_PUT(self):
        target = self.server
        target.puts.append((self.key(), self.headers.get("If-None-Match")))
        payload = self.rfile.read(int(self.headers["Content-Length"]))
        if target.fail_on == self.key():
            self.reply(503)
            return
        target.files[self.key()] = b"damaged" if target.corrupt else payload
        self.reply(201)


class RestoreMissing(unittest.TestCase):
    def start(self, files):
        server = http.server.HTTPServer(("127.0.0.1", 0), Filer)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.files = files
        server.puts = []
        server.reads = 0
        server.appears = server.corrupt = server.missing_dir = False
        server.changed = server.fail_on = None
        server.absent_status = 404
        server.url = "http://127.0.0.1:%d" % server.server_port
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server

    def setUp(self):
        # Operation locks must never use the operator's own home.
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.a = self.start({"a": b"left"})
        self.b = self.start({"b": b"right"})
        self.expected = digest({"a": b"left", "b": b"right"})

    def run_cli(self, *extra, expected=None):
        return subprocess.run(
            [
                sys.executable,
                str(CLI),
                "restore-missing",
                "--a",
                self.a.url,
                "--b",
                self.b.url,
                "--path",
                "/scope",
                "--expect-sha256",
                self.expected if expected is None else expected,
                *extra,
            ],
            capture_output=True,
            text=True,
            env=dict(os.environ, HOME=self.home.name),
            timeout=7,
        )

    def test_default_is_a_read_only_preview_before_explicit_apply(self):
        preview = self.run_cli()
        self.assertEqual(preview.returncode, 1, preview.stderr)
        self.assertIn("2 missing", preview.stdout)
        self.assertEqual(self.a.puts + self.b.puts, [])
        self.assertEqual(list(Path(self.home.name, ".cache/weedduet/locks").glob("*")), [])
        applied = self.run_cli("--apply", "--max-paths", "2", "--max-bytes", "18")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn(self.expected, applied.stdout)
        self.assertEqual(len(list(Path(self.home.name, ".cache/weedduet/locks").glob("*"))), 1)
        self.assertEqual(self.a.files, self.b.files)
        self.assertEqual(self.a.puts, [("b", "*")])
        self.assertEqual(self.b.puts, [("a", "*")])
        self.assertEqual(self.run_cli("--apply").returncode, 0)
        self.assertEqual(len(self.a.puts + self.b.puts), 2)

    def test_neither_an_unreviewed_union_nor_an_old_delete_may_be_restored(self):
        for wanted in [digest(self.a.files), digest(self.b.files), digest({}, "/other"), "f" * 64]:
            result = self.run_cli("--apply", expected=wanted)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("digest", result.stderr)
        self.assertEqual(self.a.puts + self.b.puts, [])

    def test_conflict_hidden_by_identical_metadata_blocks_unrelated_copy(self):
        self.b.files["a"] = b"else"
        result = self.run_cli("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("conflict", result.stderr)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_absent_scope_and_uncertain_absence_are_not_permission(self):
        self.b.missing_dir = True
        self.assertEqual(self.run_cli("--apply").returncode, 1)
        self.b.missing_dir = False
        self.b.absent_status = 403
        self.assertNotEqual(self.run_cli("--apply").returncode, 0)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_file_appeared_after_the_scan(self):
        self.b.appears = True
        self.assertNotEqual(self.run_cli("--apply").returncode, 0)
        self.assertEqual(self.b.files["a"], b"external")
        self.assertFalse(self.a.puts or self.b.puts)

    def test_staged_payload_must_still_match_the_independent_digest(self):
        self.a.changed = b"else"
        result = self.run_cli("--apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("changed", result.stderr)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_budget_limits_count_both_complete_copies_before_download(self):
        for key, value in [("--max-paths", "1"), ("--max-bytes", "17")]:
            result = self.run_cli(key, value, "--apply")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(key, result.stderr)
        self.assertEqual(self.a.reads + self.b.reads, 0)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_wrong_target_bytes_fail_before_next_file(self):
        self.b.corrupt = True
        self.assertEqual(self.run_cli("--apply").returncode, 1)
        self.assertEqual(len(self.b.puts), 1)
        self.assertFalse(self.a.puts)

    def test_retry_after_a_partial_write_checks_the_whole_tree_again(self):
        self.a.fail_on = "b"
        self.assertEqual(self.run_cli("--apply").returncode, 1)
        self.assertEqual(self.b.files["a"], b"left")
        self.a.fail_on = None
        self.assertEqual(self.run_cli("--apply").returncode, 0)
        self.assertEqual(self.b.puts, [("a", "*")])
        self.assertEqual(self.a.files, self.b.files)

    def test_an_abbreviated_apply_flag_cannot_grant_permission(self):
        result = self.run_cli("--ap")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.a.reads + self.b.reads, 0)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_rejects_an_alias_an_invalid_digest_and_a_force_flag(self):
        for args in [("--b", self.a.url), ("--force",), ("--expect-sha256", "no")]:
            self.assertNotEqual(self.run_cli(*args, "--apply").returncode, 0)
        self.assertEqual(self.a.reads + self.b.reads, 0)
        self.assertFalse(self.a.puts or self.b.puts)


if __name__ == "__main__":
    unittest.main()
