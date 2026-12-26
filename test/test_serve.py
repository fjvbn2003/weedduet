"""Every answer of `serve`, over real sockets on loopback, with stand-ins for the filers. No container is needed."""
import argparse
import contextlib
import http.server
import json
import re
import runpy
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

CLI = Path(__file__).resolve().parents[1] / "bin" / "weedduet"
tool = runpy.run_path(str(CLI))
GLOBALS = tool["cmd_serve"].__globals__


class FakeFiler(http.server.ThreadingHTTPServer):
    """As much of a filer as `serve` uses: the heartbeat listing and PUT, GET and DELETE of one file."""
    daemon_threads = True

    def __init__(self):
        self.beats = {"tick-a": time.time(), "tick-b": time.time()}
        self.files, self.asked, self.missing, self.refuse, self.garble = {}, [], False, False, False
        self.frozen = threading.Event()
        super().__init__(("127.0.0.1", 0), FakeHandler)
        self.url = "http://127.0.0.1:%d" % self.server_address[1]
        self.thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.frozen.clear()
        self.shutdown()
        self.server_close()

    def writes(self):
        return [m for m, _ in self.asked].count("PUT")


class FakeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self, code, body=b""):
        with contextlib.suppress(OSError):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def begin(self):
        self.server.asked.append((self.command, self.path.split("?")[0]))
        end = time.monotonic() + 10
        while self.server.frozen.is_set() and time.monotonic() < end:
            time.sleep(0.02)

    def do_GET(self):
        self.begin()
        path = self.path.split("?")[0]
        if path != "/.weedduet/tick/":
            body = self.server.files.get(path)
            return self.answer(404) if body is None else self.answer(200, b"" if self.server.garble else body)
        if self.server.missing:
            return self.answer(404)
        entries = [{"FullPath": "/.weedduet/tick/" + name, "Mode": 432,
                    "Mtime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))}
                   for name, when in sorted(self.server.beats.items())]
        self.answer(200, json.dumps({"Path": "/.weedduet/tick", "Entries": entries or None, "EmptyFolder": not entries,
                                     "ShouldDisplayLoadMore": False,
                                     "LastFileName": sorted(self.server.beats)[-1] if entries else ""}).encode())

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.begin()
        if self.server.refuse:
            return self.answer(500, b"no writable volumes")
        self.server.files[self.path] = body
        self.answer(201)

    def do_DELETE(self):
        self.begin()
        self.server.files.pop(self.path, None)
        self.answer(204)


class FakeGateway(http.server.BaseHTTPRequestHandler):
    code, body = 403, b"<Error><Code>AccessDenied</Code></Error>"

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(self.code)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Pair(unittest.TestCase):
    """Two filers and the watch of node A. The probes run only when a test calls them."""

    def setUp(self):
        self.here, self.there = FakeFiler(), FakeFiler()
        self.addCleanup(self.here.close)
        self.addCleanup(self.there.close)
        self.watch = self.new_watch()

    def new_watch(self, **change):
        args = dict(node="a", listen=("127.0.0.1", 8889), s3=None, interval=1, stale_after=10, max_age_seconds=30, timeout=0.5)
        args.update(change)
        return tool["NodeWatch"](argparse.Namespace(**args), self.here.url, self.there.url)

    def look(self, watch=None):
        """One round of all probes, as `poll` records it."""
        watch = watch or self.watch
        for side, probe in watch.probes.items():
            began = time.monotonic()
            try:
                result = probe() or None
            except Exception:
                result = None
            watch.last[side] = (result, began)
        return watch.state()

    def age(self, seconds):
        """Let SECONDS pass for everything the watch remembers."""
        w = self.watch
        w.last = {side: (r, began - seconds) for side, (r, began) in w.last.items()}
        w.beats = w.beats and (w.beats[0], w.beats[1] - seconds)
        w.stored = w.stored and w.stored - seconds


class Decisions(Pair):
    def test_nothing_is_ready_before_the_first_answer(self):
        state = self.watch.state()
        self.assertEqual(state["filer"], {"ready": False, "reasons": ["local_unavailable"]})
        self.assertEqual(state["health"]["reasons"], ["a_unavailable", "b_unavailable"])

    def test_a_healthy_pair(self):
        state = self.look()
        self.assertEqual((state["filer"]["ready"], state["health"]["ready"]), (True, True), state)
        self.assertEqual(state["s3"], {"ready": False, "reasons": ["s3_not_configured"]})
        self.assertEqual(state["nodes"], {"a": True, "b": True})

    def test_the_names_follow_the_node(self):
        # The `serve` of B asks the same two addresses with the roles exchanged.
        watch = tool["NodeWatch"](argparse.Namespace(node="b", listen=("127.0.0.1", 8889), s3=None, interval=1,
                                                     stale_after=10, max_age_seconds=30, timeout=0.5), self.here.url, self.there.url)
        self.here.frozen.set()
        state = self.look(watch)
        self.assertTrue(state["filer"]["ready"], state)
        self.assertEqual(state["health"]["reasons"], ["a_unavailable"])

    def test_a_dead_filer_is_not_offered(self):
        self.look()
        self.watch.here = "http://127.0.0.1:%d" % closed_port()
        state = self.look()
        self.assertEqual(state["filer"]["reasons"], ["local_unavailable"])
        self.assertEqual(state["health"]["reasons"], ["a_unavailable"])

    def test_a_frozen_filer_is_not_offered(self):
        self.look()
        self.here.frozen.set()
        began = time.monotonic()
        self.assertEqual(self.look()["filer"]["reasons"], ["local_unavailable"])
        # The listing got no answer, so no write is tried on top of it.
        self.assertLess(time.monotonic() - began, 1.4)
        self.assertEqual(self.here.writes(), 1)

    def test_broken_replication_keeps_the_node_in_service(self):
        self.look()
        self.there.frozen.set()
        state = self.look()
        self.assertEqual((state["filer"]["ready"], state["health"]["reasons"]), (True, ["b_unavailable"]))
        self.there.frozen.clear()
        for beats in ({"tick-a": time.time(), "tick-b": time.time() - 99}, {"tick-a": time.time()}):
            self.here.beats = beats
            state = self.look()
            self.assertTrue(state["filer"]["ready"], state)
            self.assertIn(state["health"]["reasons"], (["heartbeat_stale"], ["heartbeat_sources"]))

    def test_two_names_of_one_filer(self):
        self.watch.pair = (self.here.url, self.here.url)
        state = self.look()
        self.assertEqual((state["filer"]["ready"], state["health"]["reasons"]), (True, ["node_identity"]))

    def test_stale_answers_are_no_answers(self):
        self.look()
        self.age(9)
        self.assertTrue(self.watch.state()["filer"]["ready"])
        self.age(2)
        state = self.watch.state()
        self.assertEqual(state["filer"]["reasons"], ["local_stale"])
        self.assertEqual(state["nodes"], {"a": False, "b": False})

    def test_the_wall_clock_decides_nothing_about_this_node(self):
        self.look()
        self.here.beats = {"tick-a": time.time() + 9999, "tick-b": time.time() - 9999}
        with mock.patch.object(time, "time", return_value=0):
            state = self.look()
        self.assertTrue(state["filer"]["ready"])
        self.assertIn("clock_skew", state["health"]["reasons"])

    def test_state_holds_no_address_and_no_path(self):
        text = json.dumps(self.look())
        for word in ("127.0.0.1", "tick-", "/.weedduet", self.watch.marker):
            self.assertNotIn(word, text)


class Storing(Pair):
    """An open port is not enough: the node has to have stored something lately."""

    def test_heartbeats_that_arrive_make_a_write_unnecessary(self):
        self.look()
        self.assertEqual(self.here.writes(), 1)     # nothing is known at the start
        for _ in range(8):
            self.age(5)
            self.here.beats["tick-a"] += 5
            self.assertTrue(self.look()["filer"]["ready"])
        self.assertEqual(self.here.writes(), 1)

    def test_a_replicated_heartbeat_counts_too(self):
        self.look()
        for _ in range(5):
            self.age(9)
            self.here.beats["tick-b"] += 9
            self.look()
        self.assertEqual(self.here.writes(), 1)

    def test_without_heartbeats_the_node_is_tried(self):
        self.look()
        self.age(9)
        self.look()
        self.assertEqual(self.here.writes(), 1)
        self.age(2)
        self.assertTrue(self.look()["filer"]["ready"])
        self.assertEqual(self.here.writes(), 2)
        self.assertLess(self.watch.state()["stored_seconds"], 5)

    def test_a_removed_heartbeat_is_not_a_stored_file(self):
        self.look()
        self.age(11)
        self.here.beats.pop("tick-b")
        self.look()
        self.assertEqual(self.here.writes(), 2)

    def test_a_node_without_any_heartbeat_yet(self):
        self.here.missing = True
        state = self.look()
        self.assertEqual((state["filer"]["ready"], state["health"]["reasons"]), (True, ["heartbeat_sources"]))

    def test_a_filer_that_lists_but_does_not_store(self):
        self.here.refuse = True
        state = self.look()
        self.assertEqual(state["filer"]["reasons"], ["writes_failed"])
        self.assertIn("writes_failed", state["health"]["reasons"])
        self.assertEqual(state["nodes"], {"a": True, "b": True})

    def test_a_file_that_does_not_come_back_is_not_stored(self):
        self.here.garble = True
        self.assertEqual(self.look()["filer"]["reasons"], ["writes_failed"])

    def test_after_a_refusal_only_an_own_write_opens_the_node(self):
        self.here.refuse = True
        self.look()
        self.here.beats["tick-a"] += 5
        self.assertEqual(self.look()["filer"]["reasons"], ["writes_failed"])
        self.here.refuse = False
        self.assertTrue(self.look()["filer"]["ready"])

    def test_the_own_file_is_removed_and_never_compared(self):
        self.look()
        self.assertEqual(list(self.here.files), [self.watch.marker])
        self.assertTrue(tool["is_local"](self.watch.marker))
        self.watch.forget()
        self.assertEqual(self.here.files, {})

    def test_two_processes_do_not_share_a_file(self):
        others = [self.new_watch(node="b"), self.new_watch(listen=("127.0.0.1", 8890)), self.new_watch(listen=("::1", 8889))]
        with mock.patch.object(socket, "gethostname", return_value="another-server"):
            others.append(self.new_watch())
        self.assertEqual(len({w.marker for w in others + [self.watch]}), 5)

    def test_killed_processes_do_not_fill_the_directory(self):
        # A listing of more than one page is no answer. Enough files left behind would close both nodes for good.
        for _ in range(5):
            self.assertTrue(self.look(self.new_watch())["filer"]["ready"])      # never calls forget()
        self.assertEqual(len(self.here.files), 1)


class Gateway(Pair):
    def gateway(self, code, body):
        handler = type("Handler", (FakeGateway,), dict(code=code, body=body))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return self.new_watch(s3=server.server_address)

    def test_a_gateway_that_denies_strangers(self):
        watch = self.gateway(403, FakeGateway.body)
        self.assertEqual(self.look(watch)["s3"], {"ready": True, "reasons": []})
        self.here.frozen.set()
        state = self.look(watch)
        self.assertEqual(state["s3"]["reasons"], ["local_unavailable"])

    def test_other_answers_and_no_answer(self):
        for watch in (self.gateway(200, b"<ListAllMyBucketsResult/>"), self.gateway(403, b"proxy"),
                      self.new_watch(s3=("127.0.0.1", closed_port()))):
            state = self.look(watch)
            self.assertEqual(state["s3"], {"ready": False, "reasons": ["s3_unavailable"]})
            self.assertTrue(state["filer"]["ready"])

    def test_a_stale_gateway_answer(self):
        watch = self.gateway(403, FakeGateway.body)
        self.look(watch)
        watch.last["s3"] = (True, time.monotonic() - 11)
        self.assertEqual(watch.state()["s3"]["reasons"], ["s3_stale"])


class Poller(unittest.TestCase):
    def setUp(self):
        self.lines = []

    def order_of_probes(self, *replies):
        """Poll this node once per item of REPLIES: P for each probe and w for each wait until the next interval."""
        order, left = [], list(replies)
        args = argparse.Namespace(node="a", listen=("127.0.0.1", 8889), s3=None, interval=1, stale_after=3,
                                  max_age_seconds=30)
        watch = tool["NodeWatch"](args, "http://a:1", "http://b:1")

        def probe():
            order.append("P")
            reply = left.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        watch.probes["local"] = probe
        watch.stop = mock.Mock(is_set=lambda: not left, wait=lambda seconds: order.append("w"))
        with mock.patch.dict(GLOBALS, say=self.lines.append):
            watch.poll("local")
        return "".join(order)

    def test_a_lost_probe_is_repeated_at_once_and_only_once(self):
        up, down = {"beats": {}, "stores": True}, {"beats": {}, "stores": False}
        for lost in (None, down, OSError("cut"), KeyError("bug")):
            self.assertEqual(self.order_of_probes(up, lost, up, up), "PwPPwPw")
            # While a node is down it is asked once per interval. After an answer the next loss is repeated again.
            self.assertEqual(self.order_of_probes(up, lost, lost, lost, lost, up, lost, up), "PwPPwPwPwPwPPw")

    def test_only_changes_are_logged(self):
        up = {"beats": {}, "stores": True}
        self.order_of_probes(up, up, up, None, None, None, up)
        self.assertEqual([line.split("  ")[0] for line in self.lines],
                         ["filer: yes", "filer: no (local_unavailable)", "filer: yes"])

    def test_a_peer_that_hangs_does_not_age_this_node(self):
        args = argparse.Namespace(node="a", listen=("127.0.0.1", 8889), s3=None, interval=0.05, stale_after=0.5,
                                  max_age_seconds=30)
        watch, release = tool["NodeWatch"](args, "http://a:1", "http://b:1"), threading.Event()
        watch.probes = {"local": lambda: {"beats": {}, "stores": True}, "peer": lambda: release.wait(5)}
        with mock.patch.dict(GLOBALS, say=self.lines.append):
            threads = [threading.Thread(target=watch.poll, args=(side,)) for side in watch.probes]
            for t in threads:
                t.start()
            time.sleep(1)
            state = watch.state()
            watch.stop.set()
            release.set()
            for t in threads:
                t.join(5)
        self.assertEqual((state["filer"]["ready"], state["health"]["reasons"]), (True, ["b_unavailable"]))


class Http(Pair):
    def setUp(self):
        super().setUp()
        self.look()
        self.listener = tool["open_listener"]("127.0.0.1", 0)
        self.address = self.listener.getsockname()
        self.thread = threading.Thread(target=tool["http_loop"], args=(self.listener, self.watch.state, self.watch.stop))
        self.thread.start()
        self.addCleanup(self.finish)

    def finish(self):
        self.watch.stop.set()
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def raw(self, data):
        with socket.create_connection(self.address, 8) as s:
            s.sendall(data)
            out = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    return out
                out += chunk

    def get(self, path, method="GET"):
        head, body = self.raw(("%s %s HTTP/1.0\r\n\r\n" % (method, path)).encode()).decode("ascii").split("\r\n\r\n", 1)
        return int(head.split(" ")[1]), head, body

    def test_paths(self):
        self.assertEqual(self.get("/filer")[::2], (200, "yes\n"))
        self.assertEqual(self.get("/filer?from=haproxy")[0], 200)
        self.assertEqual(self.get("/health")[0], 200)
        self.assertEqual(self.get("/s3")[::2], (503, "no: s3_not_configured\n"))
        code, head, body = self.get("/state")
        self.assertEqual((code, json.loads(body)["tool"], json.loads(body)["node"]), (200, "weedduet", "a"))
        self.assertIn("Content-Type: application/json", head)
        for path in ("/", "/filer/", "/FILER", "/state.json", "http://x/filer"):
            self.assertEqual(self.get(path)[0], 404)

    def test_methods(self):
        for path, code in (("/filer", 200), ("/s3", 503)):
            for method in ("GET", "HEAD", "OPTIONS"):
                status, head, body = self.get(path, method)
                self.assertEqual((status, body == ""), (code, method == "HEAD"))
                self.assertGreater(int(re.search(r"Content-Length: (\d+)", head).group(1)), 0)
        for method in ("POST", "PUT", "DELETE", "get"):
            self.assertEqual(self.get("/filer", method)[0], 405)

    def test_malformed_and_oversized_requests(self):
        for data, code in ((b"\r\n\r\n", b"400"), (b"GET /filer\r\n\r\n", b"400"), (b"\x16\x03\x01\r\n\r\n", b"400"),
                           (b"GET /" + b"a" * 20000, b"431"),
                           (b"GET /filer HTTP/1.1\r\nX: " + b"a" * 9000 + b"\r\n\r\n", b"431")):
            self.assertTrue(self.raw(data).startswith(b"HTTP/1.1 " + code), data[:40])
        self.assertEqual(self.get("/filer")[0], 200)

    def test_a_slow_request_does_not_extend_its_own_deadline(self):
        with mock.patch.dict(GLOBALS, REQUEST_SECONDS=0.6):
            began = time.monotonic()
            with socket.create_connection(self.address, 5) as s:
                with contextlib.suppress(OSError):
                    for _ in range(20):
                        s.sendall(b"G")
                        time.sleep(0.1)
                self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 408 "))
            self.assertLess(time.monotonic() - began, 4)

    def test_connections_above_the_limit_are_closed_and_the_slots_come_back(self):
        self.finish()
        self.watch.stop.clear()
        with mock.patch.dict(GLOBALS, MAX_CONNECTIONS=2, REQUEST_SECONDS=1):
            self.listener = tool["open_listener"]("127.0.0.1", 0)
            self.address = self.listener.getsockname()
            self.thread = threading.Thread(target=tool["http_loop"],
                                           args=(self.listener, self.watch.state, self.watch.stop))
            self.thread.start()
            idle = [socket.create_connection(self.address, 5) for _ in range(2)]
            time.sleep(0.5)
            with contextlib.suppress(ConnectionError):
                self.assertEqual(self.raw(b"GET /filer HTTP/1.0\r\n\r\n"), b"")
            for s in idle:
                s.close()
            for _ in range(20):
                with contextlib.suppress(OSError, ValueError, IndexError):
                    if self.get("/filer")[0] == 200:
                        break
                time.sleep(0.2)
            else:
                self.fail("the slots were not released")
            self.finish()

    def test_a_request_never_starts_a_probe(self):
        before = len(self.here.asked) + len(self.there.asked)
        for _ in range(20):
            self.assertEqual(self.get("/filer")[0], 200)
        self.assertEqual(len(self.here.asked) + len(self.there.asked), before)


class CommandLine(unittest.TestCase):
    def run_cli(self, *options, urls=("http://127.0.0.1:1", "http://127.0.0.1:2")):
        return subprocess.run([sys.executable, "-B", str(CLI), "serve", "--a", urls[0], "--b", urls[1]] + list(options),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)

    def test_refuses_what_makes_no_sense(self):
        for options in ((), ("--node", "c"), ("--node", "a", "--interval", "0"), ("--node", "a", "--interval", "nan"),
                        ("--node", "a", "--stale-after", "2"), ("--node", "a", "--stale-after", "inf"),
                        ("--node", "a", "--interval", "0.2", "--stale-after", "1.1"),
                        ("--node", "a", "--max-age-seconds", "-1"), ("--node", "a", "--listen", "::1:80"),
                        ("--node", "a", "--listen", "127.0.0.1:0"), ("--node", "a", "--s3", "8.8.8.8:8333"),
                        ("--node", "a", "--s3", "127.0.0.1")):
            self.assertEqual(self.run_cli(*options).returncode, 2, options)
        self.assertEqual(self.run_cli("--node", "a", urls=("ftp://x", "http://127.0.0.1:2")).returncode, 2)

    def test_a_used_port_is_an_error(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            p = self.run_cli("--node", "a", "--listen", "127.0.0.1:%d" % s.getsockname()[1])
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"cannot listen", p.stderr)

    def test_without_filers_it_answers_503_and_stops_cleanly(self):
        for number in (signal.SIGTERM, signal.SIGINT):
            port = closed_port()
            p = subprocess.Popen([sys.executable, "-B", str(CLI), "serve", "--node", "b", "--a", "http://127.0.0.1:1",
                                  "--b", "http://127.0.0.1:2", "--listen", "127.0.0.1:%d" % port],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                for _ in range(100):
                    with contextlib.suppress(OSError):
                        with socket.create_connection(("127.0.0.1", port), 5) as c:
                            c.sendall(b"GET /filer HTTP/1.0\r\n\r\n")
                            self.assertIn(b" 503 ", c.recv(100))
                            break
                    time.sleep(0.05)
                else:
                    self.fail("no answer")
                p.send_signal(number)
                out, err = p.communicate(timeout=8)
            finally:
                if p.poll() is None:
                    p.kill()
                    p.communicate()
            self.assertEqual((p.returncode, err), (0, b""))
            self.assertIn(b"stopped", out)


if __name__ == "__main__":
    unittest.main()
