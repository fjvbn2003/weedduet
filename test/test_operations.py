"""Offline regression tests. No runtime or cluster is needed."""
import http.server
import threading
import time
import argparse
import json
from pathlib import Path
import os
import runpy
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
        if getattr(self.server, "missing", False):
            self.send_error(404)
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
            entries = [{"FullPath": "/.weedduet/tick/tick-" + n,
                        "Mtime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age))}
                       for n, age in self.server.ages.items()]
            body = {"Entries": entries, "Path": "/.weedduet/tick", "Version": "test"}
        else:
            body = self.server.listing
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_PUT(self):
        self.server.writes += 1
        self.send_error(405)


class Pair(unittest.TestCase):
    def setUp(self):
        self.a, self.b = self.start(), self.start()

    def start(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), Filer)
        server.ages = {"a": 1, "b": 2}
        server.listing = {"Path": "/", "Entries": None}
        server.writes = server.reads = 0
        server.url = "http://127.0.0.1:%d" % server.server_port
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server

    def cli(self, cmd, *opts):
        return subprocess.run([sys.executable, str(CLI), cmd, "--a", self.a.url, "--b", self.b.url] + list(opts),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=4)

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

    def test_dry_run_does_not_write_markers(self):
        self.a.listing["Entries"] = [{"FullPath": "/only-here", "FileSize": 0}]
        p = self.cli("repair", "--dry-run", "--wait", "0", "--settle", "0")
        self.assertEqual(self.a.writes + self.b.writes, 0)
        self.assertEqual(p.returncode, 1)
        self.assertIn("/only-here", p.stdout)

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


class Shutdown(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.args = argparse.Namespace(runtime="docker", name="sample", conf=directory.name, data="sample-data")
        Path(directory.name, "state.json").write_text(json.dumps(
            dict(name="sample", runtime="docker", data="sample-data", initialised=True)))
        self.changes = []
        self.running = True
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
            if self.missing or name in self.removed:
                return subprocess.CompletedProcess(cmd, 1, b"", b"missing")
            mounts = [] if self.failure == "other" else [dict(Destination=p) for p in names[name]]
            command = ["-c", "echo tick & exec weed filer.sync -a peer"] if name.endswith("-sync") else ["server", "-dir=/data"]
            if self.failure == "other":
                command = ["unrelated"]
            data = json.dumps([dict(Id=ids[name], Name="/" + name, Mounts=mounts, Config=dict(Cmd=command),
                                   State=dict(Status="running" if self.running else "exited"))]).encode()
        else:
            self.changes.append(cmd[1:])
            rc = int(action == self.failure)
            if action == "stop" and not rc and self.failure != "still running":
                self.running = False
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
                self.failure, self.running, self.changes = failure, True, []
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
        self.assertTrue(any(cmd[0] == "rm" for cmd in self.changes))
        for cmd in self.changes:
            self.assertRegex(cmd[-1], "^[0-9a-f]{64}$")
            self.assertNotIn("-f", cmd)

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


class LaunchSettings(unittest.TestCase):
    def cli(self, *options):
        return subprocess.run([sys.executable, str(CLI)] + list(options), timeout=5,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_quadlet_preview_is_non_mutating_and_restart_includes_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "units")
            p = self.cli("quadlet", "--peer", "b", "--dry-run", "--out", str(target))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.count("[Container]"), 2)
            self.assertIn("PartOf=weedduet.service", p.stdout)
            self.assertIn("PodmanArgs=--entrypoint=/bin/sh\nExec=-c ", p.stdout)
            self.assertNotIn("\nEntrypoint=", p.stdout)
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
                                 need_runtime=mock.Mock(), call=call), mock.patch("builtins.print"), \
                 mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0)):
                self.assertEqual(up(args), 0)
            call.assert_called_once_with("GET", url, timeout=3)

    def test_bad_settings_are_rejected_before_any_start(self):
        for opts in (["--publish", "8333:8333"], ["--publish", "8888"], ["--tick-seconds", "0"],
                     ["--tick-seconds", "-1"], ["--volume-size-limit-mb", "0"]):
            p = self.cli("up", "--peer", "b", "--dry-run", *opts)
            self.assertEqual(p.returncode, 2, opts)
            self.assertEqual(p.stdout, "")


if __name__ == "__main__":
    unittest.main()
