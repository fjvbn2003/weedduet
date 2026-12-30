"""Keep the operator example and the automatic routing experiment separate."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "test"))
import balancer  # noqa: E402

# In the order in which the document shows them.
EXAMPLES = ("weedduet-serve.service", "haproxy.cfg")
DOCS = ("docs/routing.md", "docs/routing.ko.md")
AUTOMATIC_NOTES = ("test/routing-automatic.md", "test/routing-automatic.ko.md")


def example(name):
    return (ROOT / "examples" / "routing" / name).read_text(encoding="utf-8")


class Documentation(unittest.TestCase):
    def test_both_languages_show_the_files(self):
        for doc in DOCS:
            text = (ROOT / doc).read_text(encoding="utf-8")
            blocks = re.findall(r"^```(?:ini|text)\n(.*?)^```$", text, re.S | re.M)
            self.assertEqual(len(blocks), len(EXAMPLES), doc)
            for name, block in zip(EXAMPLES, blocks):
                with self.subTest(doc=doc, example=name):
                    self.assertEqual(block, example(name))
                    self.assertIn("(../examples/routing/%s)" % name, text)

    def test_one_destination_and_a_separate_approval(self):
        cfg = example("haproxy.cfg")
        lines = [line.strip() for line in cfg.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        servers = [line.split() for line in lines if line.startswith("server ")]
        self.assertEqual([row[:3] for row in servers], [["server", "A", "192.0.2.11:8888"]])
        self.assertIn("init-state fully-down", cfg)
        self.assertIn("on-marked-down shutdown-sessions", cfg)
        self.assertIn("lua-load /etc/duet-route/approval.lua weedduet", lines)
        self.assertIn("tcp-request content reject unless { lua.duet-approved -m bool }", lines)
        self.assertIn("http-check connect addr 192.0.2.12 port 8889", lines)
        self.assertIn("http-check connect port 8889", lines)
        self.assertEqual([line.split()[-1] for line in lines if line.startswith("http-check send ")],
                         ["/health", "/filer", "/health", "/filer"])
        self.assertEqual([line.split()[-1] for line in lines if line.startswith("http-check expect status ")],
                         ["200", "200", "200", "200"])
        self.assertEqual([line.split("string ")[1] for line in lines if line.startswith("http-check expect string ")],
                         [r'"yes\n"', r'"yes\n"', r'"yes\n"', r'"yes\n"'])
        for doc in DOCS:
            text = (ROOT / doc).read_text(encoding="utf-8")
            self.assertIn("approval.lua", text)
            self.assertIn("HELD", text)
            self.assertIn("(../test/routing-automatic.cfg)", text)

    def test_review_is_a_separate_operator_step(self):
        for doc, experiment in zip(DOCS, AUTOMATIC_NOTES):
            guide = (ROOT / doc).read_text(encoding="utf-8")
            notes = (ROOT / experiment).read_text(encoding="utf-8")
            self.assertIn(f"(../{experiment})", guide)
            self.assertIn("(routing-automatic.cfg)", notes)
            self.assertNotIn("disable health", guide)
            self.assertNotIn("state ready", guide)
            self.assertIn("`duet hold`", guide)
            self.assertIn("`duet status`", guide)
            self.assertIn("`duet review`", guide)
            self.assertIn("`duet approve weedduet A <", guide)
            self.assertIn("rehearse.py weedduet A --expiry", guide)
            blocks = re.findall(r"^```sh\n(.*?)^```$", guide, re.S | re.M)
            self.assertTrue(blocks)
            for block in blocks:
                self.assertNotIn("duet approve", block)
                self.assertNotIn("duet review", block)

    def test_every_example_is_shown(self):
        self.assertEqual({p.name for p in (ROOT / "examples" / "routing").iterdir()}, set(EXAMPLES))

    def test_every_reason_is_explained(self):
        """A 503 that names a word nobody explains is of no use to the operator."""
        source = (ROOT / "bin" / "weedduet").read_text(encoding="utf-8")
        body = source[source.index("class NodeWatch:"):source.index("def http_answer(")]
        words = set(re.findall(r'"((?:local|writes|s3)_[a-z_]+)"', body))
        self.assertEqual(words, {"local_stale", "local_unavailable", "writes_failed", "s3_not_configured",
                                 "s3_stale", "s3_unavailable"})
        for doc in DOCS:
            text = (ROOT / doc).read_text(encoding="utf-8")
            for word in words:
                self.assertIn("`%s`" % word, text, doc)


def automatic_fixture():
    return (ROOT / "test/routing-automatic.cfg").read_text(encoding="utf-8")


class Replacements(unittest.TestCase):
    """The patterns of test/routing.sh, so that a changed example fails here and not first in CI."""

    def test_they_leave_no_documentation_address(self):
        script = (ROOT / "test" / "routing.sh").read_text(encoding="utf-8")
        sources = [
            ("$EX/" + EXAMPLES[0], example(EXAMPLES[0]), 3),
            ("test/routing-automatic.cfg", automatic_fixture(), 4),
        ]
        self.assertNotIn("$EX/haproxy.cfg", script)
        for name, source, count in sources:
            with self.subTest(example=name):
                call = re.search(r"fill %s (.*?)\) \|\|" % re.escape(name), script, re.S).group(1)
                patterns = re.findall(r'"([^"]*=>[^"]*\*\d)"', call)
                self.assertEqual(len(patterns), count)
                self.assertNotIn("192.0.2.", balancer.fill(source, patterns))

    def test_checks_follow_the_probe_addresses_on_each_platform(self):
        # Docker Desktop publishes both filers on IPv4. Only the probe for B uses IPv6.
        script = (ROOT / "test/routing.sh").read_text(encoding="utf-8")
        template = re.search(r"fill test/routing-automatic\.cfg (.*?)\) \|\|", script, re.S).group(1)
        changes = re.findall(r'"([^"]*=>[^"]*\*\d)"', template)
        ports = {"PA": "10501", "PB": "10502", "HP": "10503", "FP": "10504"}
        for a, b, check_b in (("127.0.0.1", "127.0.0.1", "[::1]"),
                              ("127.0.0.11", "127.0.0.12", "127.0.0.12")):
            with self.subTest(check_b=check_b):
                values = dict(ports, ADDR_A=a, ADDR_B=b, SERVE_B=check_b)
                substitutions = [re.sub(r"\$([A-Z_]+)", lambda m: values[m.group(1)], s) for s in changes]
                cfg = balancer.fill(automatic_fixture(), substitutions)
                self.assertIn("check port 10503 ", cfg)
                self.assertIn(f"server node_a {a}:10501\n", cfg)
                self.assertIn(f"server node_b {b}:10502 addr {check_b} backup\n", cfg)

    def test_a_changed_fixture_is_refused(self):
        with self.assertRaises(ValueError):
            balancer.fill(automatic_fixture(), ["192.0.2.11:8888=>x*2"])

    def test_the_second_server_waits_and_a_returned_one_too(self):
        text = automatic_fixture()
        self.assertEqual(re.findall(r"^ *server .*", text, re.M),
                         ["    server node_a 192.0.2.11:8888", "    server node_b 192.0.2.12:8888 backup"])
        self.assertIn("stick on dst\n", text)

    def test_the_table_has_room_for_every_connection(self):
        """HAProxy takes a new place for each connection. In a full table a move is not remembered."""
        text = automatic_fixture()
        size, unit = re.search(r"stick-table type ip size (\d+)(k?) nopurge\n", text).groups()
        self.assertGreater(int(size) * (1024 if unit else 1), int(re.search(r"maxconn (\d+)", text).group(1)))


class Judgement(unittest.TestCase):
    """What the clients of test/routing.sh saw decides over pass and fail."""

    def test_a_move_without_a_way_back(self):
        rows = [(0, 1, "a"), (10, 11, "a"), (20, 21, "closed"), (30, 31, "timeout"), (40, 41, "b"), (50, 51, "b")]
        good, text = balancer.moved(rows, 5, "a", "b")
        self.assertTrue(good)
        self.assertIn("gap 30 ms", text)
        self.assertIn("closed 1 times, timeout 1 times", text)

    def test_a_write_on_the_old_side_afterwards_fails(self):
        self.assertFalse(balancer.moved([(0, 1, "a"), (10, 11, "b"), (20, 21, "a")], 0, "a", "b")[0])

    def test_no_write_on_the_new_side_fails(self):
        self.assertFalse(balancer.moved([(0, 1, "a"), (10, 11, "closed")], 0, "a", "b")[0])

    def test_silence_is_no_proof(self):
        with tempfile.TemporaryDirectory() as directory, unittest.mock.patch("builtins.print"):
            log = os.path.join(directory, "clients.log")
            for text, expected in (("", 1), ("5 6 a\n", 0), ("5 6 a\n7 8 b\n", 1), ("1 2 b\n5 6 a\n", 0)):
                with open(log, "w") as f:
                    f.write(text)
                self.assertEqual(balancer.cmd_only(log, "4", "a"), expected, text)


class Script(unittest.TestCase):
    def test_an_unknown_part_starts_nothing(self):
        out = subprocess.run(["bash", str(ROOT / "test" / "routing.sh"), "nginx"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=10)
        self.assertEqual((out.returncode, out.stdout), (2, ""), out.stderr)


if __name__ == "__main__":
    unittest.main()
