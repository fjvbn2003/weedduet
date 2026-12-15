"""Do not mistake an unavailable client or an under-replicated control for a comparison."""

import json
import unittest
from unittest.mock import Mock, patch

import compare_volumes as cv


class VolumeControls(unittest.TestCase):
    def test_requests_only_go_to_one_test_port_on_loopback(self):
        self.assertEqual(cv.port("127.0.0.1:42001\n"), 42001)
        for value in (
            "0.0.0.0:80",
            "127.0.0.1:0",
            "127.0.0.1:65536",
            "127.0.0.1:8888\n127.0.0.1:8889",
            "host:8888",
            "127.0.0.1:2000/path",
            "",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cv.port(value)

    def test_one_known_chunk_in_the_001_control(self):
        chunk = {"file_id": "4,2810de1687", "size": 12}
        base = {"Replication": "001", "FileSize": 12, "chunks": [chunk]}
        self.assertEqual(cv.chunk_id(base, 12), chunk["file_id"])
        # 3.85 omits Replication for an inherited policy.
        self.assertEqual(cv.chunk_id({"FileSize": 12, "chunks": [chunk]}, 12), chunk["file_id"])
        for edit in (
            {"Replication": "000"},
            {"FileSize": 11},
            {"chunks": []},
            {"chunks": [chunk, chunk]},
            {"chunks": [{"file_id": "4,1", "size": 1}]},
            {"chunks": [{**chunk, "file_id": "x/../../"}]},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                cv.chunk_id({**base, **edit}, 12)

    def test_locations_must_be_distinct_and_on_the_expected_servers(self):
        a, b = "10.99.0.11:8080", "10.99.0.12:8080"
        for nodes, good in (
            ((a, b), True),
            ((b, a), True),
            ((a,), False),
            ((b, b), False),
            ((a, b, b), False),
            ((a, "other"), False),
            ((), False),
        ):
            body = {"locations": [{"url": v} for v in nodes]}
            with self.subTest(nodes=nodes):
                self.assertIs(cv.placed(body, {a, b}), good)
                self.assertIs(cv.placed(body, {a}), nodes == (a,))

    def test_001_refusal_must_come_from_the_filer_and_explain_the_replicated_write(self):
        reason = {"error": "assign volume: failed to find writable volumes for replication:001"}
        self.assertTrue(cv.replication_error(500, json.dumps(reason).encode()))
        observed = {
            "error": "rpc error: code = Unknown desc = failed to find writable volumes "
            "for collection: replication:001 ttl: error: No writable volumes"
        }
        self.assertTrue(cv.replication_error(500, json.dumps(observed).encode()))
        self.assertFalse(cv.replication_error(500, json.dumps(observed).replace("001", "010").encode()))
        for code, body in (
            (201, reason),
            (403, reason),
            (503, {}),
            (500, {"error": "disk full"}),
            (500, {"error": "failed to find writable volumes for replication:0010"}),
            (500, {"error": "assign replication:001 failed to authenticate"}),
            (500, {"unrelated": "replication:001"}),
            (500, {"error": "not authoritative"}),
        ):
            with self.subTest(code=code, body=body):
                self.assertFalse(cv.replication_error(code, json.dumps(body).encode()))
        self.assertFalse(cv.replication_error(500, b"proxy unavailable"))

    def test_compare_checks_bytes_at_both_volumes(self):
        pair = object.__new__(cv.Pair)
        pair.volumes = {"a": 10001, "b": 10002}
        pair.request = Mock(return_value=(200, b"good"))
        pair.verify_copies("7,ab12", b"good")
        self.assertEqual({a[0][0] for a in pair.request.call_args_list}, {10001, 10002})
        for second in ((200, b"evil"), (302, b"good"), (404, b"")):
            pair.request = Mock(side_effect=[(200, b"good"), second])
            with self.subTest(second=second), self.assertRaises(RuntimeError):
                pair.verify_copies("7,ab12", b"good")

    def test_discover_published_ports_again_after_b_restarts(self):
        pair = object.__new__(cv.Pair)
        pair.cluster = True
        pair.names = {"a": "pair-a", "b": "pair-b"}
        pair.mapping = Mock(side_effect=[10001, 10002, 10003, 10004, 10001, 10002, 10003, 10005])
        pair.run = Mock()
        pair.discover()
        self.assertEqual(pair.volumes, {"a": 10003, "b": 10004})
        pair.restart(("b",))
        pair.run.assert_called_once_with("start", "pair-b")
        self.assertEqual(pair.volumes, {"a": 10003, "b": 10005})
        pair.mapping = Mock(side_effect=[10001, 10002, 10003, 10003])
        with self.assertRaises(ValueError):
            pair.restart(("b",))

    def test_unknown_liveness_must_not_be_counted_as_stopped(self):
        pair = object.__new__(cv.Pair)
        pair.names = {"a": "sandbox-a", "b": "sandbox-b"}
        pair.run = Mock()
        for value in ("", "0", "false\ntrue", "False", "error"):
            pair.run.return_value = value
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                pair.running("b")
        for value in ("true", "false"):
            pair.run.return_value = value + "\n"
            self.assertIs(pair.running("b"), value == "true")

    def test_rejects_arbitrary_targets_before_contacting_runtime(self):
        with patch.object(cv.subprocess, "run") as run:
            with self.assertRaises((ValueError, OSError)):
                cv.Pair("/", "cluster", "10.99.0.11", "10.99.0.12")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
