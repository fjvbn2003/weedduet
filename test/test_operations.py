"""Offline regression tests. No runtime or cluster is needed."""
import http.server
import threading
import time
import argparse
import json
from pathlib import Path
import os
import runpy
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


CLI = Path(__file__).resolve().parents[1] / "bin" / "weedduet"
tool = runpy.run_path(str(CLI))


class CheckOutput(unittest.TestCase):
    def probe(self, *options):
        with tempfile.TemporaryDirectory() as d:
            # No real runtime can be contacted. A broken config/runtime must be
            # representable to an alert rule without copying stderr to a label.
            cmd = [sys.executable, str(CLI), "check"] + ["--a", "http://127.0.0.1:1", "--b", "http://127.0.0.1:2"] + list(options)
            return subprocess.run(cmd, env={"PATH": d}, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True, timeout=10)

    def test_missing_dependency_is_reported_as_degraded(self):
        p = self.probe("--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        result = json.loads(p.stdout)
        self.assertIs(result["healthy"], False)
        self.assertEqual(result["schema"], 1)
        self.assertEqual(result["tool"], "weedduet")
        self.assertTrue(result["reasons"])
        self.assertFalse(any(result["nodes"].values()))
        self.assertEqual(p.stderr, "")

    def test_failure_emits_scrapable_zero(self):
        p = self.probe("--prometheus")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn('duet_healthy{tool="weedduet"} 0', p.stdout.splitlines())
        for family in ("duet_healthy", "duet_node_up", "duet_fault"):
            self.assertIn("# TYPE %s gauge" % family, p.stdout.splitlines())
            self.assertIn("# HELP %s " % family, p.stdout)
        self.assertEqual(p.stderr, "")

    def test_refuses_invalid_limits_and_ambiguous_formats(self):
        for options in (("--json", "--prometheus"), ("--max-age-seconds", "-1"), ("--timeout", "0")):
            self.assertEqual(self.probe(*options).returncode, 2)


class Filer(http.server.BaseHTTPRequestHandler):
    """Serve the listing contract, including a healthy peer whose copy is late."""
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith(getattr(self.server, "redirect", ())):
            self.send_response(302)
            self.send_header("Location", self.server.destination + self.path)
            self.end_headers()
            return
        if getattr(self.server, "missing", False):
            self.send_error(404)
            return
        if self.path.endswith("?metadata=true"):
            entry = next((e for e in self.server.listing["Entries"] or []
                          if e["FullPath"] == self.path.split("?")[0]), None)
            self.send_response(200 if entry else 404)
            self.end_headers()
            self.wfile.write(json.dumps(dict({"Mode": 0o660}, **entry)).encode() if entry else b"")
            return
        if self.path == "/raw":
            self.server.reads += 1
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.raw)
            return
        if getattr(self.server, "changing", False):
            self.server.listing["Entries"][0]["Mtime"] = str(time.monotonic())
        if self.path.startswith("/topics/?"):
            if not hasattr(self.server, "topics"):
                self.send_error(404)
                return
            body = {"Path": "/topics", "Entries": self.server.topics}
        elif "/.weedduet/tick/" in self.path:
            # A live node's file keeps its age. One of a stopped node, in `stopped`, keeps its time.
            now = {n: time.time() - age for n, age in self.server.ages.items()}
            entries = [{"FullPath": "/.weedduet/tick/tick-" + n, "Mtime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))}
                       for n, when in sorted(dict(now, **self.server.stopped).items())]
            body = {"Entries": entries, "Path": "/.weedduet/tick", "Version": "test"}
        else:
            body = dict(self.server.listing)
            if body.get("Path") == "/":
                import urllib.parse
                body["Path"] = urllib.parse.unquote(self.path.split("?")[0]).rstrip("/")
        if self.path.startswith("/private/?"):
            body["Entries"] = None
        body.setdefault("ShouldDisplayLoadMore", False)
        body.setdefault("EmptyFolder", not body.get("Entries"))
        if body.get("Entries") and isinstance(body["Entries"][0], dict):
            body.setdefault("LastFileName", body["Entries"][-1].get("FullPath", "").split("/")[-1])
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_PUT(self):
        self.server.writes += 1
        self.send_error(405)

    def do_DELETE(self):
        self.server.deleted.append(self.path)
        name = self.path.rsplit("/tick-", 1)[-1]
        gone = self.server.stopped.pop(name, None) is None and self.server.ages.pop(name, None) is None
        self.send_response(404 if gone else 204)
        self.end_headers()

    def do_POST(self):
        # The 3.85 filer creates a directory only when the request has no Content-Type.
        self.server.writes += 1
        path, _, mode = self.path.partition("/?mode=")
        self.send_response(500 if self.headers["Content-Type"] else 201)
        self.end_headers()
        if not self.headers["Content-Type"]:
            self.server.listing["Entries"] = [{"FullPath": path, "Mode": 1 << 31 | int(mode, 8)}]


class Filers(unittest.TestCase):
    def setUp(self):
        # Operation locks must never use the operator's own home.
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.a, self.b = self.start(), self.start()

    def start(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), Filer)
        server.ages, server.stopped, server.deleted = {"a": 1, "b": 2}, {}, []
        server.listing = {"Path": "/", "Entries": None}
        server.writes = server.reads = 0
        server.url = "http://127.0.0.1:%d" % server.server_port
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server

    def cli(self, cmd, *opts):
        return subprocess.run([sys.executable, str(CLI), cmd, "--a", self.a.url, "--b", self.b.url] + list(opts),
                              env=dict(os.environ, HOME=self.home.name),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=4)


class Pair(Filers):
    def test_one_outdated_copy_is_degraded_while_both_answer(self):
        self.b.ages["a"] = 120
        p = self.cli("check", "--json", "--max-age-seconds", "30")
        self.assertEqual(p.returncode, 1, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["nodes"], {"a": True, "b": True})
        self.assertIn("heartbeat_stale", r["reasons"])
        self.assertGreaterEqual(r["metrics"]["heartbeat_age_seconds"], 120)
        self.assertEqual(self.cli("check", "--max-age-seconds", "180").returncode, 0)
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_requires_two_distinct_heartbeat_sources_on_both_sides(self):
        self.b.ages = {"b": 1}
        self.assertEqual(self.cli("check").returncode, 1)
        self.b.ages = {"b": 1, "other": 1}
        self.assertEqual(self.cli("check").returncode, 1)
        self.b.ages = {"a": -600, "b": 1}
        self.assertEqual(self.cli("check").returncode, 1)

    def test_address_alias_aborts_before_probes_or_repairs(self):
        self.b.url = self.a.url.replace("127.0.0.1", "localhost")
        report = self.cli("check", "--json")
        self.assertEqual(report.returncode, 1)
        self.assertEqual(json.loads(report.stdout)["reasons"], ["node_identity"])
        for command in (("verify", "--json"), ("status", "--timeout", "0"),
                        ("repair", "--force", "--settle", "0", "--wait", "0")):
            self.assertGreater(self.cli(*command).returncode, 0)
        self.assertEqual(self.a.reads + self.a.writes, 0)
        for suffix in ("/.", "/other", "/..", "/%2e", "//proxy"):
            self.b.url = self.a.url + suffix
            self.assertNotEqual(self.cli("verify").returncode, 0)

    def test_listing_and_payload_redirects_cannot_certify_an_alias(self):
        self.raw_pair(b"A-updated", b"B-updated")
        self.b.destination = self.a.url
        self.b.redirect = "/?"
        r = self.cli("verify", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["error"], "cannot_compare")
        self.b.redirect = "/raw"
        r = self.cli("verify", "--read-data", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["unreadable_b"], ["/raw"])
        self.assertEqual(self.a.reads, 1)

    def test_inconsistent_or_ambiguous_pages_never_claim_equality(self):
        item = {"FullPath": "/raw", "FileSize": 0}
        for data in ({"Entries": None, "Path": "/other"},
                     {"Entries": None, "Path": "/", "EmptyFolder": False},
                     {"Entries": [item], "Path": "/", "LastFileName": "other"},
                     {"Entries": [item], "Path": "/", "EmptyFolder": True},
                     {"Entries": [item], "Path": "/", "LastFileName": {}},
                     {"Entries": [dict(item, FullPath="/bad\u0000name")], "Path": "/"},
                     {"Entries": [dict(item, FullPath="/bad\udfff")], "Path": "/"}):
            self.a.listing = self.b.listing = data
            with self.subTest(page=data):
                p = self.cli("verify", "--json", "--summary")
                self.assertEqual(p.returncode, 2)
                self.assertEqual(json.loads(p.stdout), {"error": "cannot_compare"})
                self.assertNotIn("Traceback", p.stderr)

    def test_duplicate_json_fields_and_incomplete_pagination_cannot_hide_files(self):
        visit = tool["list_dir"]
        for encoded in (b'{"Path":"","Entries":[],"Entries":null,"ShouldDisplayLoadMore":false,"EmptyFolder":true}',
                        b'{"Path":"","Entries":null,"EmptyFolder":true}',
                        b'{"Path":"","Entries":null,"ShouldDisplayLoadMore":false}'):
            with self.subTest(doc=encoded), self.assertRaises(OSError), mock.patch.dict(
                    visit.__globals__, call=mock.Mock(return_value=(200, encoded))):
                visit("http://unused", "/")

    def test_minimum_suppresses_unexpected_empty_success_and_summary_omits_paths(self):
        self.assertEqual(self.cli("verify").returncode, 0)
        r = self.cli("verify", "--json", "--min-files", "1")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["error"], "below_min_files")
        self.a.listing["Entries"] = [{"FullPath": "/private-customer", "FileSize": 0}]
        for options in ([], ["--json"]):
            p = self.cli("verify", "--min-files", "2", "--summary", *options)
            self.assertEqual(p.returncode, 1)
            self.assertNotIn("private-customer", p.stdout + p.stderr)
            self.assertNotIn(self.a.url, p.stdout + p.stderr)
            if options:
                self.assertEqual(json.loads(p.stdout)["counts"]["only_a"], 1)
        self.a.missing = self.b.missing = True
        p = self.cli("verify", "--path", "/private-customer", "--summary")
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("private-customer", p.stdout + p.stderr)

    def test_saved_digest_detects_matching_loss_on_both_servers(self):
        import hashlib
        self.raw_pair(b"A-updated", b"A-updated")
        options = ("--read-data", "--json", "--summary", "--min-files", "1")
        p = self.cli("verify", *options)
        self.assertEqual(p.returncode, 0, p.stderr)
        saved = json.loads(p.stdout)["tree_sha256"]
        payload = hashlib.sha256(b"A-updated").hexdigest()
        wire = 'weedduet-tree-v1\n["root","/"]\n["file","/raw",9,"' + payload + '"]\n'
        self.assertEqual(saved, hashlib.sha256(wire.encode("ascii")).hexdigest())
        for side in (self.a, self.b):
            side.listing["Entries"][0]["Mtime"] = "2030-01-01"
        self.assertEqual(self.cli("verify", "--expect-sha256", saved, *options).returncode, 0)
        self.raw_pair(b"B-updated", b"B-updated")
        self.assertEqual(self.cli("verify", *options).returncode, 0)
        r = self.cli("verify", "--expect-sha256", saved, *options)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["error"], "tree_mismatch")
        self.assertNotIn("tree_sha256", json.loads(r.stdout))
        self.assertEqual(self.a.writes + self.b.writes, 0)
        self.assertEqual(self.cli("verify", "--expect-sha256", saved).returncode, 2)
        self.assertEqual(self.cli("verify", "--expect-sha256", "x"*64, *options).returncode, 2)
        self.assertEqual(self.cli("verify", "--limit", "-1").returncode, 2)

    def test_digest_is_stable_across_listing_order_and_binds_paths_and_scope(self):
        digest = tool["tree_digest"]
        files = {"/dir/x": "1"*64, "/dir/y": "2"*64}
        tree = {"/dir/x": ("file", 2, "a", ""), "/dir/y": ("file", 2, "b", "")}
        pin = digest("/", tree, files)
        self.assertEqual(pin, digest("/", dict(reversed(list(tree.items()))), files))
        self.assertNotEqual(pin, digest("/dir", tree, files))
        self.assertNotEqual(pin, digest("/", tree, dict(zip(files, reversed(list(files.values()))))))
        self.assertNotEqual(pin, digest("/", dict(tree, **{"/empty": ("dir", 0, "", "")}), files))

    def test_unreadable_partial_or_over_budget_tree_cannot_issue_a_digest(self):
        self.raw_pair(b"A-updated", b"")
        for options in ([], ["--max-bytes", "1"]):
            p = self.cli("verify", "--read-data", "--json", "--summary", *options)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertNotIn("/raw", p.stdout + p.stderr)
            self.assertNotIn("tree_sha256", json.loads(p.stdout))

    def test_dry_run_does_not_write_markers(self):
        self.a.listing["Entries"] = [{"FullPath": "/only-here", "FileSize": 0}]
        p = self.cli("repair", "--dry-run", "--wait", "0", "--settle", "0")
        self.assertEqual(self.a.writes + self.b.writes, 0)
        self.assertEqual(p.returncode, 1)
        self.assertIn("/only-here", p.stdout)

    def test_repair_creates_a_missing_directory_with_its_mode(self):
        self.a.listing["Entries"] = [{"FullPath": "/private", "Mode": 1 << 31 | 0o700}]
        p = self.cli("repair", "--force", "--wait", "0", "--settle", "0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.b.listing["Entries"], self.a.listing["Entries"])

    def test_verify_never_certifies_a_filer_against_itself(self):
        self.b.url = self.a.url + "/"
        self.assertNotEqual(self.cli("verify").returncode, 0)

    @staticmethod
    def system_log(server):
        server.listing["Entries"] = [{"FullPath": "/topics", "Mode": 1 << 31}]
        server.topics = [{"FullPath": "/topics/.system", "Mode": 1 << 31}]

    def test_local_system_log_parent_alone_is_neither_replication_drift_nor_a_repair(self):
        for filer, other in ((self.a, self.b), (self.b, self.a)):
            other.listing["Entries"] = None
            with self.subTest(side=filer.url):
                self.system_log(filer)
                p = self.cli("verify", "--json", "--read-data")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                for key in ("only_a", "only_b", "kind_mismatch"):
                    self.assertFalse(json.loads(p.stdout)[key])
                p = self.cli("repair", "--dry-run", "--wait", "0", "--settle", "0")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("nothing to repair", p.stdout)
                self.assertNotIn("/topics", p.stdout)
                self.assertEqual(self.a.writes + self.b.writes, 0)
                filer.listing["Entries"] = None
                del filer.topics

    def test_user_topics_and_empty_directories_remain_visible(self):
        self.system_log(self.a)
        self.a.topics.append({"FullPath": "/topics/orders", "FileSize": 0})
        p = self.cli("verify", "--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["only_a"], ["/topics", "/topics/orders"])
        for entries in ([], [{"FullPath": "/topics/.system", "Mode": 0}]):
            self.a.topics = entries
            p = self.cli("verify", "--json")
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(json.loads(p.stdout)["only_a"], ["/topics"])

    def test_explicit_topics_scope_and_file_directory_conflicts_are_not_hidden(self):
        self.system_log(self.a)
        p = self.cli("verify", "--path", "/topics", "--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["only_a"], ["/topics"])
        self.b.listing["Entries"] = [{"FullPath": "/topics", "FileSize": 0}]
        p = self.cli("verify", "--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["kind_mismatch"], ["/topics"])
        p = self.cli("repair", "--dry-run", "--wait", "0", "--settle", "0")
        self.assertEqual(p.returncode, 1)
        self.assertIn("SKIP  /topics", p.stdout)

    def test_invalid_directory_listing_is_not_an_empty_tree(self):
        for invalid in ({}, {"Entries": [{"FullPath": "/../other"}]},
                        {"Entries": None, "ShouldDisplayLoadMore": True}):
            self.a.listing = invalid
            p = self.cli("verify")
            self.assertEqual(p.returncode, 2)
            self.assertNotIn("IDENTICAL", p.stdout)
            self.assertNotIn("Traceback", p.stderr)

    def test_pagination_must_make_progress(self):
        self.a.listing = {"Entries": [{"FullPath": "/one"}], "ShouldDisplayLoadMore": True,
                          "LastFileName": "one"}
        p = self.cli("verify")
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("Traceback", p.stderr)

    def test_path_budget_blocks_the_entire_plan_before_copying(self):
        self.a.listing["Entries"] = [{"FullPath": "/" + n, "FileSize": 0} for n in ("one", "two")]
        p = self.cli("repair", "--force", "--wait", "0", "--settle", "0", "--max-paths", "1")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("2", p.stderr)
        self.assertEqual(self.b.writes, 0)
        self.assertEqual(len(list(Path(self.home.name, ".cache/weedduet/locks").glob("*"))), 1)

    def raw_pair(self, a, b):
        for server, body in ((self.a, a), (self.b, b)):
            server.listing["Entries"] = [{"FullPath": "/raw", "FileSize": 9, "chunks": [{"e_tag": "same"}]}]
            server.raw = body

    def test_verify_reports_a_short_200_even_when_both_listings_match(self):
        self.raw_pair(b"A-updated", b"")
        self.assertEqual(self.cli("verify").returncode, 0)
        p = self.cli("verify", "--read-data", "--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        status = json.loads(p.stdout)
        self.assertEqual(status["unreadable_b"], ["/raw"])
        self.assertEqual(status["unreadable_a"], [])
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_read_data_compares_bytes_even_when_chunk_tags_match(self):
        self.raw_pair(b"A-updated", b"B-updated")
        p = self.cli("verify", "--read-data", "--json")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["content_differs"], ["/raw"])
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_equal_corruption_is_reported_against_filer_md5(self):
        self.raw_pair(b"something", b"something")
        for server in (self.a, self.b):
            server.listing["Entries"][0]["Md5"] = "bZ70kHXzF2sHPzPAuUNRSg=="
        p = self.cli("verify", "--read-data")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("unreadable on A", p.stdout)
        self.assertIn("unreadable on B", p.stdout)
        self.assertNotIn("IDENTICAL", p.stdout)

    def test_read_budget_counts_both_endpoints_before_the_first_get(self):
        self.raw_pair(b"A-updated", b"A-updated")
        p = self.cli("verify", "--read-data", "--max-bytes", "17")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("18", p.stderr)
        self.assertEqual(self.a.reads + self.b.reads, 0)
        p = self.cli("verify", "--read-data", "--max-bytes", "18")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("IDENTICAL", p.stdout)
        self.assertEqual(self.a.reads + self.b.reads, 2)
        self.assertEqual(self.cli("verify", "--max-bytes", "10").returncode, 2)

    def test_byte_budget_blocks_the_entire_repair_before_copying(self):
        self.raw_pair(b"A-updated", b"")
        self.b.listing["Entries"] = []
        p = self.cli("repair", "--force", "--settle", "0", "--wait", "0", "--max-bytes", "8")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("--max-bytes", p.stderr)
        self.assertEqual(self.a.reads + self.b.writes, 0)

    def test_changed_listing_invalidates_an_equal_read(self):
        self.raw_pair(b"A-updated", b"A-updated")
        self.a.changing = True
        p = self.cli("verify", "--read-data")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("changed", p.stderr)
        self.assertNotIn("IDENTICAL", p.stdout)

    def test_a_short_read_must_not_replace_the_target(self):
        self.a.listing["Entries"] = [{"FullPath": "/short", "FileSize": 2000, "Md5": "AAAAAAAAAAAAAAAAAAAAAA=="}]
        p = self.cli("repair", "--force", "--wait", "0", "--settle", "0")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.b.writes, 0)
        self.assertIn("size", p.stdout.lower())



    def test_two_missing_scopes_are_not_a_verified_directory(self):
        self.a.missing = self.b.missing = True
        for args in (["verify"], ["repair", "--dry-run", "--wait", "0"]):
            p = self.cli(*args, "--path", "/typo")
            self.assertEqual(p.returncode, 2)
            self.assertIn("missing", p.stderr)
            self.assertNotIn("IDENTICAL", p.stdout)
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_an_empty_scoped_directory_on_one_side_still_needs_copying(self):
        self.b.missing = True
        p = self.cli("verify", "--json", "--path", "/documents/")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["only_a"], ["/documents"])
        p = self.cli("repair", "--dry-run", "--wait", "0", "--settle", "0", "--path", "/documents")
        self.assertEqual(p.returncode, 1)
        self.assertIn("would copy A -> B  /documents", p.stdout)
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_incomplete_listings_and_nonfinite_waits_fail_closed(self):
        self.a.listing = {"Entries": [], "ShouldDisplayLoadMore": 0}
        self.assertEqual(self.cli("verify").returncode, 2)
        for option, value in (("--settle", "nan"), ("--wait", "inf"), ("--settle", "-1")):
            p = self.cli("repair", "--force", option, value)
            self.assertEqual(p.returncode, 2)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.a.writes + self.b.writes, 0)

    def test_path_scope_is_absolute_and_cannot_escape_the_selected_tree(self):
        for path in ("relative", "/src/../dst", "/src/./file", "//other", "/.weedduet", "/topics/.system"):
            p = self.cli("verify", "--path", path)
            self.assertEqual(p.returncode, 2, path)
            self.assertNotIn("IDENTICAL", p.stdout)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.cli("verify", "--path", "/a folder/").returncode, 0)

    def test_malformed_metadata_cannot_make_distinct_files_equal(self):
        for opts in ({"FileSize": -1}, {"FileSize": "32"}, {"Mode": "file"},
                     {"Md5": "bogus"}, {"Md5": "YQ=="}, {"chunks": [None]},
                     {"FileSize": 40, "chunks": [{}]}, {"FileSize": 40}):
            for server in self.a, self.b:
                server.listing["Entries"] = [dict(opts, FullPath="/name")]
            p = self.cli("verify")
            self.assertEqual(p.returncode, 2, opts)
            self.assertNotIn("Traceback", p.stderr)
            self.assertNotIn("IDENTICAL", p.stdout)

    def test_same_size_modified_source_is_not_uploaded(self):
        import base64
        body = b"changed"
        self.a.raw = body
        self.a.listing["Entries"] = [{"FullPath": "/raw", "FileSize": len(body),
                                      "Md5": base64.b64encode(bytes(16)).decode()}]
        p = self.cli("repair", "--force", "--wait", "0", "--settle", "0")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.b.writes, 0)
        self.assertIn("checksum", p.stdout.lower())

    def test_changing_paths_are_not_reported_as_a_successful_repair(self):
        self.a.listing["Entries"] = [{"FullPath": "/changing", "FileSize": 0}]
        self.a.changing = True
        p = self.cli("repair", "--force", "--wait", "0", "--settle", "0")
        self.assertEqual(p.returncode, 1)
        self.assertIn("changing", p.stderr)
        self.assertEqual(self.b.writes, 0)


class ReplacedNode(Filers):
    """Node b was replaced by node-b2. Its old heartbeat file is on both filers."""

    def setUp(self):
        super().setUp()
        for filer in (self.a, self.b):
            filer.ages, filer.stopped = {"a": 1, "node-b2": 2}, {"b": time.time() - 128}

    def forget(self, name, *opts):
        return self.cli("forget-node", name, "--wait", "1.5", *opts)

    def refused(self, name, text):
        p = self.forget(name, "--yes")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(text, p.stderr)
        self.assertEqual(self.a.deleted + self.b.deleted, [])

    def test_text_output_names_the_sources_and_the_report_keeps_its_fields(self):
        p = self.cli("check")
        self.assertEqual(p.returncode, 1)
        self.assertRegex(p.stdout, r"\ADEGRADED heartbeat_sources\n3 heartbeat sources: a, b \(old, 1[23]\d s\), node-b2\. ")
        report = json.loads(self.cli("check", "--json").stdout)
        self.assertEqual(set(report), {"schema", "tool", "healthy", "nodes", "reasons", "metrics"})
        self.assertEqual((report["reasons"], report["metrics"]), (["heartbeat_sources"], {}))
        self.assertNotIn("node-b2", self.cli("check", "--prometheus").stdout)

    def test_different_lists_and_unprintable_names_are_shown_per_side(self):
        self.b.stopped = {}
        self.a.stopped = {"b\x1b[31m": 1}
        self.assertRegex(self.cli("check").stdout, r"A has a, b\?\?31m \(old, \d+ s\), node-b2; B has a, node-b2\.")

    def test_only_an_explicit_yes_removes_the_file_on_both_sides(self):
        p = self.forget("b")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("Run again with --yes", p.stdout)
        self.assertEqual(self.a.deleted + self.b.deleted, [])
        p = self.forget("b", "--yes")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.a.deleted + self.b.deleted, ["/.weedduet/tick/tick-b"] * 2)
        self.assertEqual(self.cli("check").returncode, 0)

    def test_a_removal_that_reached_one_side_can_be_finished(self):
        self.a.stopped = {}
        self.assertEqual(self.forget("b", "--yes").returncode, 0)
        self.assertEqual(self.b.stopped, {})

    def test_a_live_node_is_never_removed(self):
        self.refused("node-b2", "wrote a heartbeat")
        # Its clock is ten minutes behind, or ahead.
        for age in (600, -600):
            self.a.ages["node-b2"] = self.b.ages["node-b2"] = age
            self.refused("node-b2", "That node is alive")

    def test_a_cut_link_never_shows_that_a_live_node_is_gone(self):
        # Each filer gets the heartbeats of its own node only, and the other one looks old there.
        for filer, own, other in ((self.a, "a", "node-b2"), (self.b, "node-b2", "a")):
            filer.ages, filer.stopped = {own: 1}, {other: time.time() - 300, "b": time.time() - 400}
        for name in ("a", "node-b2"):
            self.refused(name, "wrote a heartbeat")
        self.refused("b", "new heartbeats of no node reached both filers")

    def test_a_node_that_is_down_is_not_a_node_that_is_gone(self):
        for filer in (self.a, self.b):
            filer.ages, filer.stopped = {"a": 1}, {"b": time.time() - 300}
        self.refused("b", "new heartbeats of a reached both filers")
        self.b.missing = True
        self.refused("b", "no heartbeat listing from node B")

    def test_a_name_without_a_file_and_a_path_are_refused(self):
        self.refused("c", "no heartbeat file of c")
        for name in ("../b", "b/..", ""):
            self.assertEqual(self.forget(name, "--yes").returncode, 2)

    def test_up_says_when_the_data_knows_two_other_names(self):
        args = argparse.Namespace(node_id="host-1")
        note = tool["name_note"](args, self.a.url + "/")
        self.assertIn("as host-1, and its data already has heartbeats of a, b, node-b2", note)
        args.node_id = "a"
        self.assertEqual(tool["name_note"](args, self.a.url + "/"), "")
        self.a.missing, args.node_id = True, "host-1"
        self.assertEqual(tool["name_note"](args, self.a.url + "/"), "")


class OperatorLock(unittest.TestCase):
    def test_busy_node_refuses_mutations_but_still_reports_health(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "PATH": home}
            options = ["--name", "test"]  # no container runtime on PATH
            with mock.patch.dict(os.environ, env):
                with tool["operation_lock"]("test"):
                    p = subprocess.run([sys.executable, str(CLI), "down"] + options, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
                    self.assertEqual(p.returncode, 1, p.stderr)
                    self.assertIn(b"busy", p.stderr)
                    p = subprocess.run([sys.executable, str(CLI), "check", "--json"] + ["--a", "http://127.0.0.1:1", "--b", "http://127.0.0.1:2"], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
                    self.assertIs(json.loads(p.stdout)["healthy"], False)
                    with tool["operation_lock"]("another-node"):
                        pass
                with tool["operation_lock"]("test"):
                    pass


class QuadletStartup(unittest.TestCase):
    """A reboot can leave the exited sidecar holding the old server's network."""

    def setUp(self):
        self.server = self.container("store", "server", "a")
        self.sync = self.container("store-sync", "sync", "b")
        self.calls = []

    @staticmethod
    def container(name, role, key):
        sync = role == "sync"
        return {
            "Name": name, "Id": key * 64, "Image": "c" * 64,
            "Config": {
                "Labels": {"PODMAN_SYSTEMD_UNIT": name + ".service", "io.github.fjvbn2003.weedduet.role": role},
                "Cmd": ["-c", "tick & exec weed filer.sync -a peer:8888"] if sync else ["server", "-dir=/data"],
            },
            "State": {"Status": "exited" if sync else "created", "Running": False, "Paused": False},
            "HostConfig": {"NetworkMode": "container:" + "a" * 64 if sync else "slirp4netns", "AutoRemove": True},
            "Mounts": [] if sync else [{"Destination": "/data"}],
            "Dependencies": ["a" * 64] if sync else [],
        }

    def check(self, apply=True, broken=None):
        def podman(argv, **opts):
            self.assertEqual(argv[:3], ["podman", "--remote=false", "container"])
            self.assertGreater(opts["timeout"], 0)
            op, key = argv[3:]
            self.calls.append((op, key))
            if op == broken:
                return subprocess.CompletedProcess(argv, 125, b"", b"storage unavailable")
            if op == "rm":
                self.assertEqual(key, "b" * 64)
                self.sync = None
                return subprocess.CompletedProcess(argv, 0, b"", b"")
            obj = {"store": self.server, "store-sync": self.sync}[key]
            if op == "exists":
                return subprocess.CompletedProcess(argv, int(obj is None), b"", b"")
            self.assertEqual(op, "inspect")
            return subprocess.CompletedProcess(argv, 0, json.dumps([obj]).encode(), b"")

        args = argparse.Namespace(name="store", remove_stopped_sync=apply)
        with mock.patch.object(subprocess, "run", side_effect=podman), mock.patch("builtins.print"):
            return tool["cmd_quadlet_check"](args)

    def test_removes_only_the_stopped_dependency_by_id(self):
        self.assertEqual(self.check(), 0)
        self.assertEqual(self.check(), 0)
        self.assertEqual([call for call in self.calls if call[0] == "rm"], [("rm", "b" * 64)])

    def test_fresh_and_stopped_server_without_sync_are_left_alone(self):
        self.sync = None
        self.assertEqual(self.check(), 0)
        self.server = None
        self.assertEqual(self.check(), 0)
        self.assertNotIn("rm", dict(self.calls))

    def test_stale_server_exit_blocks_even_an_otherwise_safe_replacement(self):
        for code, oom in ((137, False), (1, True)):
            with self.subTest(code=code, oom=oom):
                self.setUp()
                self.server["State"].update(Status="exited", ExitCode=code, OOMKilled=oom)
                with self.assertRaises(SystemExit):
                    self.check()
                self.assertNotIn("rm", dict(self.calls))

    def test_preflight_never_stops_a_live_container_or_touches_an_unrelated_one(self):
        for field, value in (
            (("State", "Running"), True), (("State", "Paused"), True),
            (("State", "Status"), "running"), (("HostConfig", "AutoRemove"), False),
            (("Config", "Labels"), {}), (("Config", "Cmd"), ["sleep", "30"]),
            (("Config", "Labels", "PODMAN_SYSTEMD_UNIT"), "test.service"),
            (("Config", "Labels", "io.github.fjvbn2003.weedduet.role"), "different"),
            (("Name",), "other"), (("Id",), "a2b3"), (("Id",), None),
        ):
            for key in ("server", "sync"):
                with self.subTest(key=key, field=field, value=value):
                    self.setUp()
                    obj = getattr(self, key)
                    for attr in field[:-1]:
                        obj = obj[attr]
                    obj[field[-1]] = value
                    with self.assertRaises(SystemExit):
                        self.check()
                    self.assertNotIn("rm", dict(self.calls))

    def test_unknown_pair_and_failed_runtime_leave_state_intact(self):
        for change in (
            lambda: self.sync.update(Dependencies=[]),
            lambda: self.sync.update(Image="d" * 64),
            lambda: self.sync.update(Mounts=[{"Destination": "/data"}]),
            lambda: self.sync.update(Id=self.server["Id"]),
            lambda: self.sync["HostConfig"].update(NetworkMode="container:someone"),
            lambda: self.server.update(Mounts=[]),
            lambda: setattr(self, "server", None),
        ):
            with self.subTest(change=change):
                self.setUp()
                change()
                with self.assertRaises(SystemExit):
                    self.check()
                self.assertNotIn("rm", dict(self.calls))
        for broken in ("exists", "inspect", "rm"):
            self.setUp()
            with self.subTest(broken=broken), self.assertRaises(SystemExit):
                self.check(broken=broken)
            self.assertIsNotNone(self.sync)

    def test_inspection_requires_explicit_cleanup(self):
        with self.assertRaises(SystemExit):
            self.check(apply=False)
        self.assertNotIn("rm", dict(self.calls))


class Shutdown(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.args = argparse.Namespace(runtime="docker", name="sample", conf=directory.name, data="sample-data")
        Path(directory.name, "state.json").write_text(json.dumps(
            dict(name="sample", runtime="docker", data="sample-data", initialised=True)))
        self.changes = []
        self.stopped = set()
        self.missing = False
        self.failure = ""
        self.removed = set()

    def runtime(self, cmd, **opts):
        action = cmd[1]
        rc, data = 0, b""
        if self.failure == "runtime":
            return subprocess.CompletedProcess(cmd, 1, b"", b"unavailable")
        if action == "container" and cmd[2] == "ls":
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if action == "container" and cmd[2] == "inspect":
            name = cmd[-1]
            names = {'sample': ['/data'], 'sample-sync': ['/data']}
            ids = {n: ("%064x" % (i + 1)) for i, n in enumerate(names)}
            name = next((n for n, cid in ids.items() if name == cid), name)
            if self.missing or ids[name] in self.removed:
                return subprocess.CompletedProcess(cmd, 1, b"", b"missing")
            mounts = [] if self.failure == "other" else [dict(Destination=p) for p in names[name]]
            command = ["-c", "echo tick & exec weed filer.sync -a peer"] if name.endswith("-sync") else ["server", "-dir=/data"]
            if self.failure == "other":
                command = ["unrelated"]
            if self.failure == "second server":
                command = ["server", "-dir=/data"]
            data = json.dumps([dict(Id=ids[name], Name="/" + name, Mounts=mounts, Config=dict(Cmd=command),
                                   State=dict(Status="exited" if ids[name] in self.stopped else "running",
                                              ExitCode=137 if self.failure == "killed" else 0,
                                              OOMKilled=self.failure == "oom"))]).encode()
        else:
            self.changes.append(cmd[1:])
            rc = int(action == self.failure)
            if action == "stop" and not rc and self.failure != "still running":
                self.stopped.add(cmd[-1])
            if action == "rm" and not rc:
                self.removed.add(cmd[-1])
        return subprocess.CompletedProcess(cmd, rc, data, b"error")

    def down(self):
        with mock.patch.object(subprocess, "run", side_effect=self.runtime), \
             mock.patch("shutil.which", return_value="docker"), mock.patch("builtins.print"):
            return tool["cmd_down"](self.args)

    def test_runtime_or_stop_failure_never_reports_success_or_forces_removal(self):
        for failure in ("runtime", "other", "stop", "still running", "rm"):
            with self.subTest(failure=failure):
                self.failure, self.stopped, self.changes = failure, set(), []
                with self.assertRaises(SystemExit) as e:
                    self.down()
                self.assertEqual(e.exception.code, 1)
                if failure in ("runtime", "other"):
                    self.assertEqual(self.changes, [])
                if failure != "rm":
                    self.assertFalse(any(cmd[0] == "rm" for cmd in self.changes))
                for cmd in self.changes:
                    self.assertNotIn("-f", cmd)

    def test_only_a_confirmed_stopped_container_is_removed_by_id(self):
        self.assertEqual(self.down(), 0)
        self.assertEqual([cmd[2] for cmd in self.changes if cmd[0] == "stop"], ["30", "60"])
        self.assertEqual(self.removed, {"%064x" % 1, "%064x" % 2})
        for cmd in self.changes:
            self.assertRegex(cmd[-1], "^[0-9a-f]{64}$")
            self.assertNotIn("-f", cmd)

    def test_server_named_like_a_sync_is_never_stopped_as_a_helper(self):
        self.failure = "second server"
        with self.assertRaises(SystemExit):
            self.down()
        self.assertEqual(self.changes, [])

    def test_sync_is_never_treated_as_its_own_server(self):
        with mock.patch.object(subprocess, "run", side_effect=self.runtime), mock.patch("builtins.print"):
            with self.assertRaises(SystemExit):
                tool["stop_container"]("docker", "sample-sync", 60)
        self.assertEqual(self.changes, [])

    def test_server_stop_allows_a_minute_even_if_the_sync_has_already_exited(self):
        self.removed.add("%064x" % 2)
        self.assertEqual(self.down(), 0)
        self.assertEqual(self.changes[0], ["stop", "-t", "60", "%064x" % 1])

    def test_keep_a_killed_server_even_if_stop_succeeds_or_down_is_repeated(self):
        server = "%064x" % 1
        for cause in ("killed", "oom"):
            with self.subTest(cause=cause):
                self.failure, self.stopped, self.changes = cause, set(), []
                self.removed = {"%064x" % 2}
                for _ in range(2):
                    with self.assertRaises(SystemExit) as error:
                        self.down()
                    self.assertEqual(error.exception.code, 1)
                self.assertEqual(self.changes, [["stop", "-t", "60", server]])
                self.assertNotIn(server, self.removed)

    def test_an_already_absent_container_does_not_require_a_stop(self):
        self.missing = True
        self.assertEqual(self.down(), 0)
        self.assertEqual(self.changes, [])

    def test_rejects_path_components_in_node_names_before_opening_state(self):
        with tempfile.TemporaryDirectory() as home:
            cmd = [sys.executable, str(CLI), "down", "--name", "../elsewhere", "--runtime", "docker"]
            p = subprocess.run(cmd, env={"PATH": "", "HOME": home}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"--name", p.stderr)



class UnitSettings(unittest.TestCase):
    def test_multiline_quadlet_values_are_refused_before_opening_the_config_directory(self):
        with tempfile.TemporaryDirectory() as home:
            cmd = [sys.executable, "-B", str(CLI), "quadlet", "--out", "unit\nvalue"] + ['--peer', 'two']
            p = subprocess.run(cmd, env={"HOME": home, "PATH": ""}, cwd=home, timeout=5,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"line", p.stderr)
            self.assertFalse(list(Path(home).iterdir()))


class InstalledClient(unittest.TestCase):
    def setUp(self):
        # Keep locks out of the operator's home. A checkout path may contain
        # characters that cannot be embedded in the generated user unit.
        self.home = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.home.cleanup)
        self.installed = Path(self.home.name, "weedduet")
        self.installed.write_bytes(CLI.read_bytes())


class LaunchSettings(InstalledClient):
    def cli(self, *options):
        return subprocess.run([sys.executable, str(self.installed)] + list(options), timeout=5,
                              env=dict(os.environ, HOME=self.home.name),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_server_grace_belongs_to_the_runtime_not_the_weed_command(self):
        for runtime in ("podman", "docker"):
            p = self.cli("up", "--peer", "b", "--runtime", runtime, "--dry-run")
            self.assertEqual(p.returncode, 0, p.stderr)
            server, sync = map(shlex.split, p.stdout.splitlines())
            index = server.index("--stop-timeout")
            self.assertEqual(server[index + 1], "60")
            self.assertLess(index, server.index("server"))
            self.assertNotIn("--stop-timeout", sync)
        p = self.cli("quadlet", "--peer", "b", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        server, sync = p.stdout.split("# weedduet-sync.container")
        self.assertIn("PodmanArgs=--stop-timeout=60", server.split("[Service]")[0].splitlines())
        self.assertIn("TimeoutStopSec=90", server.split("[Service]")[1].splitlines())
        self.assertNotIn("stop-timeout", sync)

    def test_quadlet_preview_is_non_mutating_and_restart_includes_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "units")
            p = self.cli("quadlet", "--peer", "b", "--dry-run", "--out", str(target))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.count("[Container]"), 2)
            self.assertIn("PartOf=weedduet.service", p.stdout)
            first, second = p.stdout.split("# weedduet-sync.container")
            self.assertIn("Label=io.github.fjvbn2003.weedduet.role=server", first)
            self.assertIn("Label=io.github.fjvbn2003.weedduet.role=sync", second)
            self.assertIn("--image-volume=ignore", second)
            self.assertNotIn("--image-volume=ignore", first)
            line, = [s for s in first.splitlines() if s.startswith("ExecStartPre=")]
            self.assertIn(str(self.installed.resolve()), shlex.split(line.split("=", 1)[1]))
            self.assertEqual(shlex.split(line.split("=", 1)[1])[-4:],
                             ["quadlet-check", "--name", "weedduet", "--remove-stopped-sync"])
            self.assertIn("PodmanArgs=--entrypoint=/bin/sh\nExec=-c ", p.stdout)
            self.assertNotIn("\nEntrypoint=", p.stdout)
            self.assertFalse(target.exists())

    def test_quadlet_rejects_a_hash_in_the_program_path_before_writing_units(self):
        target = Path(self.home.name, "units")
        self.installed = self.installed.rename(Path(self.home.name, "weedduet#1"))
        p = self.cli("quadlet", "--peer", "b", "--out", str(target))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("plain absolute paths", p.stderr)
        self.assertFalse(target.exists())

    def test_unit_output_replaces_only_the_named_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp, "one.container")
            keep = Path(tmp, "keep")
            keep.write_text("notes")
            unit.symlink_to(keep)
            p = self.cli("quadlet", "--peer", "b", "--name", "one", "--out", tmp)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(keep.read_text(), "notes")
            self.assertEqual(len(list(Path(self.home.name, ".cache/weedduet/locks").glob("*"))), 1)
            self.assertFalse(unit.is_symlink())
            self.assertEqual(unit.stat().st_mode & 0o777, 0o600)

    def test_filer_probe_uses_the_published_http_port_in_any_position(self):
        for publish, url in (("192.0.2.11:9411:8888", "http://192.0.2.11:9411/"),
                             ("0.0.0.0:9412:8888/tcp", "http://127.0.0.1:9412/"),
                             ("9413:8888", "http://127.0.0.1:9413/"),
                             ("[::1]:9414:8888", "http://[::1]:9414/")):
            args = argparse.Namespace(name="test", runtime="podman", dry_run=False, peer="b",
                                      publish=["127.0.0.1:9444:18888", publish])
            call = mock.Mock(return_value=(200, b""))
            up = tool["cmd_up"]
            with mock.patch.dict(up.__globals__, run_cmds=lambda args: (["server"], ["sync"]),
                                 need_runtime=mock.Mock(), call=call, name_note=lambda *a: ""), \
                 mock.patch("builtins.print"), \
                 mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0)):
                self.assertEqual(up(args), 0)
            call.assert_called_once_with("GET", url, timeout=3)

    def test_bad_settings_are_rejected_before_any_start(self):
        for opts in (["--publish", "8333:8333"], ["--publish", "8888"], ["--tick-seconds", "0"],
                     ["--tick-seconds", "-1"], ["--volume-size-limit-mb", "0"]):
            p = self.cli("up", "--peer", "b", "--dry-run", *opts)
            self.assertEqual(p.returncode, 2, opts)
            self.assertEqual(p.stdout, "")


class SyncRecovery(InstalledClient):
    """The sync container shares the server's network namespace, which dies with the server."""

    def script(self, *opts):
        p = subprocess.run([sys.executable, str(self.installed), "up", "--runtime", "docker", "--peer", "b", "--node-id",
                            "offline-test", "--dry-run", *opts], timeout=5, env=dict(os.environ, HOME=self.home.name),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return shlex.split(p.stdout.splitlines()[1])[-1]

    def test_sync_waits_only_for_the_local_filer_and_has_a_retry_limit(self):
        # The prefix runs before any heartbeat or sync child. Only fake
        # listeners and a fake sleep are available on the test PATH.
        work = Path(self.home.name)
        trace = work / "trace"
        probe = work / "nc"
        probe.write_text(
            "#!/bin/sh\n"
            'echo "$*" >> "$TRACE"\n'
            'case "$*" in *" 18888") test "$HTTP_ONLY" != yes ;; *) exit 0 ;; esac\n'
        )
        probe.chmod(0o700)
        pause = work / "sleep"
        pause.write_text('#!/bin/sh\necho "pause $1" >> "$TRACE"\n')
        pause.chmod(0o700)
        ready = tool["sync_startup"]()
        self.assertTrue(self.script().startswith(ready))
        self.assertNotIn("$", ready)
        preview = subprocess.run([sys.executable, str(self.installed), "quadlet", "--peer", "b", "--dry-run"],
                                 env=dict(os.environ, HOME=self.home.name), timeout=5, check=True,
                                 stdout=subprocess.PIPE, universal_newlines=True)
        self.assertIn('Exec=-c "' + ready, preview.stdout)

        def launch(http_only):
            trace.write_text("")
            env = {"TRACE": str(trace), "HTTP_ONLY": http_only, "PATH": str(work)}
            subprocess.run(["/bin/sh", "-ec", ready + "exit 0"], env=env, timeout=5, check=True)
            return trace.read_text().splitlines()

        http = "-z -w 1 127.0.0.1 8888"
        rpc = "-z -w 1 127.0.0.1 18888"
        self.assertEqual(launch("no"), [http, rpc])
        self.assertEqual(launch("yes"), [http, rpc, "pause 2"] * 30)
        probe.unlink()
        self.assertEqual(launch("yes"), [])

    def run_loop(self, outcomes):
        """Run the generated loop with stand-ins. Return the heartbeat numbers at which it stopped PID 1.

        One letter per heartbeat: c copied, p copy failed but the filer's port is open, x nothing listens.
        """
        work = Path(self.home.name)
        (work / "outcomes").write_text(outcomes)
        (work / "beats").write_text("")
        (work / "stops").write_text("")
        stub = work / "stubs"
        stub.mkdir()
        for name, body in {
            "weed": """[ "$1" = filer.copy ] || { while [ ! -e "$WORK/done" ]; do /bin/sleep 0.02; done; exit 0; }
printf x >> "$WORK/beats"
n=$(wc -c < "$WORK/beats"); state=$(cut -c $((n)) "$WORK/outcomes")
[ -n "$state" ] || { : > "$WORK/done"; /bin/sleep 5; }
printf %s "$state" > "$WORK/state"
[ "$state" = c ]
""",
            "nc": 'case "$*" in *" -w "*) exit 0 ;; esac\n[ "$(cat "$WORK/state")" = p ]\n',
            "sleep": "exit 0\n",
        }.items():
            (stub / name).write_text("#!/bin/sh\n" + body)
            (stub / name).chmod(0o700)
        # Never signal the PID 1 of the machine that runs this test.
        script = self.script().replace("kill -TERM 1", 'wc -c < "$WORK/beats" >> "$WORK/stops"')
        self.assertNotIn("kill", script)
        script = script.replace("/tmp/", self.home.name + "/")
        with subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True,
                              env={"PATH": "%s:/usr/bin:/bin" % stub, "WORK": str(work)}) as p:
            try:
                p.wait(timeout=20)
            finally:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        return [int(n) for n in (work / "stops").read_text().split()]

    def test_sync_exits_when_nothing_listens_on_the_local_filer_port(self):
        self.assertEqual(self.run_loop("cc" + "x" * 6 + "c"), [8])

    def test_a_short_outage_does_not_stop_the_sync(self):
        self.assertEqual(self.run_loop("xxxxxcxxxxxc"), [])

    def test_a_short_heartbeat_interval_does_not_shorten_the_wait(self):
        for tick, beats in (("1", 30), ("4", 8), ("5", 6), ("60", 6)):
            self.assertIn("[ $n -lt %d ] ||" % beats, self.script("--tick-seconds", tick))

    def test_a_refused_copy_on_a_listening_filer_does_not_stop_the_sync(self):
        self.assertEqual(self.run_loop("c" + "p" * 12), [])

    def test_up_stops_its_own_sync_and_quadlet_leaves_it_to_systemd(self):
        self.assertIn("kill -TERM 1", self.script())
        # An unescaped $ would be expanded by systemd. PartOf= already restarts this unit.
        p = subprocess.run([sys.executable, str(self.installed), "quadlet", "--peer", "b", "--dry-run"], timeout=5,
                           env=dict(os.environ, HOME=self.home.name), stdout=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("$", p.stdout)
        self.assertIn("exec weed filer.sync ", p.stdout)


if __name__ == "__main__":
    unittest.main()
