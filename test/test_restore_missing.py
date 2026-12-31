"""Restore only reviewed, missing files. Exercise the CLI against real loopback HTTP."""

import base64
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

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
        if self.path == "/?metadata=true":
            if getattr(target, "no_root", False):
                self.reply(404)
                return
            self.reply(200, json.dumps(dict({"FullPath": "/", "Mode": 1 << 31 | 0o755}, **target.root)).encode())
            return
        if self.path.endswith("?metadata=true"):
            key = self.key()
            if key not in target.files:
                self.reply(404)
                return
            entry = {"FullPath": "/scope/" + key, "FileSize": len(target.files[key]), "chunks": [{"e_tag": "same"}],
                     "Mode": 0o660, "Crtime": "2026-01-02T00:00:00Z"}
            self.reply(200, json.dumps(dict(entry, **target.meta.get(key, {}))).encode())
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
        # Store what the 3.85 filer stores from a PUT.
        query = parse_qs(urlsplit(self.path).query)
        extended = {k: v for k, v in self.headers.items()
                    if k.startswith(("Seaweed-", "X-Amz-Meta-")) or k == "Cache-Control"}
        tags = self.headers.get("X-Amz-Tagging")
        extended.update(("X-Amz-Tagging-" + t.split("=")[0], t.split("=")[1]) for t in (tags or "").split("&") if t)
        target.meta[self.key()] = {
            "Mode": int(query["mode"][0], 8) if "mode" in query else 0o660,
            "TtlSec": {"30d": 2592000, "10M": 25920000}[query["ttl"][0]] if "ttl" in query else 0,
            "Mime": self.headers["Content-Type"].encode("latin-1").decode("utf-8"),
            "Uid": target.root.get("Uid", 0),
            "Extended": {k: base64.b64encode(v.encode()).decode() for k, v in extended.items()},
        }
        self.reply(201)


class RestoreMissing(unittest.TestCase):
    def start(self, files):
        server = http.server.HTTPServer(("127.0.0.1", 0), Filer)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.files = files
        server.puts = []
        server.meta = {}
        server.root = {}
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

    def test_the_copy_keeps_metadata_mode_and_ttl(self):
        # A filer that runs as another user owns the files on both sites.
        self.a.root = self.b.root = {"Uid": 1000}
        self.a.meta["b"] = self.b.meta["b"] = {"Uid": 1000}
        fields = {"Cache-Control": b"max-age=60", "Seaweed-Owner": b"team-a", "X-Amz-Meta-Invoice": b"4711",
                  "X-Amz-Tagging-class": b"archive", "X-Seaweedfs-Upload-Id": b"only the S3 gateway needs this"}
        self.a.meta["a"] = {"Mode": 0o4755, "TtlSec": 25920000, "Mime": 'application/pdf; name="\uac00.pdf"', "Uid": 1000,
                            "Extended": {k: base64.b64encode(v).decode() for k, v in fields.items()}}
        result = self.run_cli("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        kept = dict(self.a.meta["a"], Extended=dict(self.a.meta["a"]["Extended"]))
        del kept["Extended"]["X-Seaweedfs-Upload-Id"]
        self.assertEqual(self.b.meta["a"], kept)

    def test_metadata_that_a_put_cannot_store_blocks_the_copy(self):
        for meta, name in [({"Extended": {"Other": "MQ=="}}, "Other"),
                           ({"Extended": {"Seaweed-ETag": "MQ=="}}, "Seaweed-ETag"),
                           ({"Extended": {"Seaweed-Note": base64.b64encode(b"a\r\nb").decode()}}, "Seaweed-Note"),
                           ({"TtlSec": 61}, "TtlSec"), ({"Mode": 0o777 | 1 << 27}, "Mode"), ({"Uid": 1000}, "Uid"),
                           ({"Mime": "text/plain\n"}, "Mime")]:
            # The file comes last in the plan. The first one must not be copied either.
            self.b.meta["b"] = meta
            for options in ([], ["--apply"]):
                result = self.run_cli(*options)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('CANNOT COPY  "/scope/b": a copy would lose this metadata: %s. Nothing copied' % name,
                              result.stdout)
                self.assertIn("1 of 2 files cannot be copied. 0 copies confirmed", result.stderr)
        self.assertFalse(self.a.puts or self.b.puts)

    def test_invalid_metadata_of_the_last_file_stops_the_first_put(self):
        # The first file would copy fine. The second one has an unreadable entry.
        for meta in ({"Extended": {"Seaweed-Note": "YQ==?"}},
                     {"Extended": {"Seaweed-Note": "YQ"}},
                     {"Extended": {"Seaweed-Note": 7}},
                     {"Extended": ["Seaweed-Note"]},
                     {"Extended": {"X-Amz-Tagging-": "YQ=="}},
                     {"Extended": {"X-Amz-Meta-Owner ": "YQ=="}},
                     {"Mime": 1}, {"Uid": False}, {"Gid": -1}):
            for options in ([], ["--apply"]):
                with self.subTest(meta=meta, options=options):
                    self.a.files, self.b.files = {"a": b"left"}, {"b": b"right"}
                    self.a.meta.clear()
                    self.a.puts.clear()
                    self.b.puts.clear()
                    self.b.meta["b"] = meta
                    result = self.run_cli(*options)
                    self.assertFalse(self.a.puts or self.b.puts)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn('CANNOT COPY  "/scope/b"', result.stdout)
                    self.assertIn("0 copies confirmed", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

    def test_missing_target_root_is_not_proof_of_matching_ownership(self):
        self.a.no_root = True
        result = self.run_cli("--apply")
        self.assertFalse(self.a.puts or self.b.puts)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("target root", result.stdout)
        self.assertIn("0 copies confirmed", result.stderr)

    def repair(self, *options):
        return subprocess.run([sys.executable, str(CLI), "repair", "--a", self.a.url, "--b", self.b.url, "--path",
                               "/scope", "--force", "--wait", "0", "--settle", "0", *options],
                              capture_output=True, text=True, env=dict(os.environ, HOME=self.home.name), timeout=7)

    def test_repair_copies_the_other_files_and_the_preview_names_the_refused_one(self):
        self.a.meta["a"] = {"Uid": 1000}
        preview = self.repair("--dry-run")
        self.assertIn("cannot copy A -> B  /scope/a: a copy would lose this metadata: Uid", preview.stdout)
        self.assertIn("would copy B -> A  /scope/b", preview.stdout)
        self.assertIn("1 paths would be copied", preview.stdout)
        self.assertFalse(self.a.puts or self.b.puts)
        result = self.repair()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("1 copied, 1 failed", result.stdout)
        self.assertEqual((self.a.puts, self.b.puts), ([("b", None)], []))

    def test_a_field_that_the_target_did_not_store_is_an_error(self):
        # This filer stores Cache-Control, but not Expires.
        self.a.meta["a"] = {"Extended": {"Expires": "MA=="}}
        result = self.run_cli("--apply")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("differs from the source: Extended Expires", result.stderr)

    def test_a_ttl_must_not_expire_on_an_older_target(self):
        self.b.files = {"a": b"other", "b": b"right"}
        self.a.files["b"] = b"right"
        def at(age):
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - age)) + ".5Z"

        day = 86400
        # Age of the source, age of the target. The copy expires 30 days after the target was created.
        for source, target, code in ((0, 4 * day, 1), (29 * day, 31 * day, 1), (0, 4, 0), (day, 0, 0), (day, day, 0)):
            self.a.meta["a"] = {"TtlSec": 30 * day, "Crtime": at(source)}
            self.b.meta["a"], self.b.puts = {"Crtime": at(target)}, []
            self.b.files["a"] = b"other"
            result = self.repair("--prefer", "a")
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            self.assertEqual("s before the source. Nothing copied" in result.stdout, code == 1)
            self.assertEqual(len(self.b.puts), 1 - code)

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
