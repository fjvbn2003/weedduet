"""The transfer drill must not authorize any unrelated difference or print raw logs."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

import partial_transfer as transfer
from file_receipts import expected, reviewed_digest
from sandbox import CONTAINERS


class Fixture(unittest.TestCase):
    def setUp(self):
        self.paths = [f"/t02/b-{i}.txt" for i in range(23, 51)]
        self.report = dict(
            files_a=72,
            files_b=100,
            only_a=[],
            only_b=self.paths,
            kind_mismatch=[],
            content_differs=[],
            unreadable_a=[],
            unreadable_b=[],
        )
        self.plan = [
            "28 missing files, 84 bytes to copy",
            *(f'B -> A  "{p}"' for p in self.paths),
            "Preview only. Freeze all writers before using --apply.",
        ]
        self.warnings = [
            f"W1215 18:25:53.735518 filer_sink.go:133 replicate entry chunks {p}: copy 1,123: read part 1,123"
            for p in self.paths
        ]

    def test_handshake_is_tied_to_the_fixture(self):
        self.assertEqual(
            reviewed_digest("t02"), "d89f4cc3961ac71b91905e2c453755b596f778784ed4c000b2325386c579ae62"
        )
        self.assertTrue(transfer.matches(self.report, self.plan))
        self.assertIn("gap-sync", CONTAINERS)
        self.assertLess(CONTAINERS.index("gap-sync"), CONTAINERS.index("a"))

    def test_the_picture_marks_the_paths_compared_in_the_recorded_run(self):
        folder = Path(__file__).parent / "results"
        data = json.loads((folder / "partition-rejoin.json").read_bytes())
        self.assertEqual(data["client_tree_sha256"], reviewed_digest("t02"))
        # The earlier public build had counts only.
        self.assertIsNone(data["actions"]["warning_path_overlap"])
        self.assertIsNone(data["actions"]["reason"])
        actual = data["reproduction"]["named"]
        missing = actual["a_get_404_for_b"]
        self.assertEqual(missing, [28, *range(33, 51)])
        self.assertEqual(missing, actual["a_distinct_b_ids_with_lookup_failure"])
        self.assertEqual(100 - len(missing), actual["files_a"])
        self.assertEqual(100, actual["files_b"])
        root = ElementTree.parse(folder / "partition-rejoin.svg").getroot()
        marked = [el for el in root.iter() if el.get("id", "").startswith("b-")]
        self.assertEqual([el.get("id") for el in marked], [f"b-{i}" for i in range(1, 51)])
        for i, cell in enumerate(marked, 1):
            code = 404 if i in missing else 200
            self.assertEqual(cell.find("{*}title").text, f"b-{i}.txt · HTTP {code}")
            self.assertEqual(cell.find("{*}text").text, str(i))
            self.assertEqual(cell.find("{*}path") is not None, i in missing)

    def test_two_hosts_detect_a_different_reference_with_the_same_size(self):
        root = Path(__file__).resolve().parents[1]
        run = json.loads((root / "test/results/ubuntu/partition-pair.json").read_bytes())
        self.assertEqual((run["hosts"], run["site_per_guest"]), (2, 1))
        self.assertIs(run["automatic_promotion"], False)
        self.assertEqual(run["check_while_cut"], ["b_unavailable"])
        self.assertEqual(run["verify"]["tree_sha256"], reviewed_digest("t02"))
        self.assertEqual(run["verify_exit"], 0)
        self.assertFalse(any(run["verify"]["counts"].values()))
        self.assertIs(run["same_digest_from_b"], True)
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)
            for name, text in expected("t02"):
                (tree / name).write_bytes(text.encode("ascii"))
            for mode, first in (("approved", b"a1"), ("negative", b"x1")):
                (tree / "a-1.txt").write_bytes(first)
                command = [sys.executable, str(root / "examples/review_tree.py"), str(tree), "--path", "/t02"]
                ref = json.loads(subprocess.check_output(command))
                self.assertEqual((ref["files"], ref["bytes"]), (100, 282))
                self.assertEqual(ref, run["references"][mode])
                matches = ref["tree_sha256"] == run["verify"]["tree_sha256"]
                self.assertEqual(matches, mode == "approved")
                for side in ("a", "b"):
                    self.assertEqual(run["http201"][side], 50)
                    self.assertEqual(run["read_while_cut"][side], 50)
                    self.assertEqual(run["read_after_rejoin"][side], ref["files"])
                    self.assertEqual(run["verify"]["files_" + side], ref["files"])
                    result = run["closed_tree_metrics"][mode][side]
                    self.assertEqual(result["collector_success"], 1)
                    self.assertEqual(result["exit"], int(not matches))
                    self.assertEqual(result["healthy"], int(matches))
                    self.assertEqual(result["weedduet_tree_verified"], int(matches))
                    self.assertIs(result["tree_mismatch"], not matches)

    def test_the_count_alone_cannot_authorize_a_copy(self):
        for key, value in (
            ("only_b", self.paths[1:] + ["/t02/b-99.txt"]),
            ("only_b", self.paths[:-1] + self.paths[:1]),
            ("only_a", ["/t02/x"]),
            ("files_a", 71),
            ("files_b", 101),
            ("files_a", 72.0),
            ("kind_mismatch", ["x"]),
            ("content_differs", ["x"]),
            ("unreadable_a", ["x"]),
            ("unreadable_b", ["x"]),
            ("error", "cannot_compare"),
        ):
            with self.subTest(key=key, value=value):
                self.assertFalse(transfer.matches({**self.report, key: value}, self.plan))
        self.assertFalse(transfer.matches(None, self.plan))

    def test_rejects_a_changed_direction_scope_or_budget(self):
        for change in ("B -> A", "/t02/", "84 bytes", "28 missing", "Preview"):
            lines = [s.replace(change, "changed") for s in self.plan]
            self.assertFalse(transfer.matches(self.report, lines))
        self.assertFalse(transfer.matches(self.report, self.plan[:-1]))
        self.assertFalse(transfer.matches(self.report, self.plan + self.plan[1:2]))

    def test_diagnostics_count_known_t02_paths_and_never_print_logs(self):
        lines = self.warnings[:2] + [
            self.warnings[0],
            self.warnings[0].replace("b-23", "a-1"),
            self.warnings[0].replace("b-23", "a-50"),
            self.warnings[0].replace("b-23", "a-51"),
            self.warnings[0].replace("b-23", "a-02"),
            self.warnings[0].replace("b-23", "a-0"),
            self.warnings[0].replace("t02", "t01"),
            "/other client password=private-data",
        ]
        run = subprocess.run(
            [sys.executable, str(Path(transfer.__file__)), "diagnose"],
            input="\n".join(lines),
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "4\n")
        self.assertFalse(run.stderr)

    def test_split_requires_each_original_half_on_its_own_site(self):
        a = sorted(f"/t02/a-{n}.txt" for n in range(1, 51))
        b = sorted(f"/t02/b-{n}.txt" for n in range(1, 51))
        cut = dict(self.report, files_a=50, files_b=50, only_a=a, only_b=b)
        self.assertTrue(transfer.split(cut))
        for bad in (
            dict(cut, only_a=b, only_b=a),
            dict(cut, only_b=b[1:] + b[:1]),
            dict(cut, only_a=a[:-1] + a[:1]),
            dict(cut, files_a=50.0),
            dict(cut, unreadable_b=[b[0]]),
            dict(cut, files_b=51),
            self.report, {}, None,
        ):
            self.assertFalse(transfer.split(bad))

    def test_warning_correlation_compares_paths_in_each_pull_direction(self):
        # Equal counts can still refer to disjoint files.
        lines = self.warnings[:2] + [self.warnings[1]] + [self.warnings[0].replace("b-23", "a-5")]
        report = dict(self.report, files_a=98, files_b=99, only_b=self.paths[2:4], only_a=["/t02/a-5.txt"])
        self.assertEqual(transfer.correlation(lines, report, "a"), (3, 2, 0, 0))
        self.assertEqual(transfer.correlation(lines, report, "b"), (3, 1, 1, 0))
        self.assertEqual(transfer.correlation(self.warnings, self.report, "a"), (28, 28, 28, 0))
        self.assertEqual(transfer.correlation([], self.report, "a"), (0, 28, 0, 0))

    def test_lookup_errors_must_refer_to_missing_files_and_count_each_path_once(self):
        suffix = ": dial tcp: lookup private-host on 10.99.0.1:53: no such host"
        extra = self.warnings[0].replace("b-23", "a-20")
        lines = [
            self.warnings[0] + suffix,
            self.warnings[0] + suffix,
            self.warnings[1] + ": connection refused",
            self.warnings[2] + ": no such host",
            extra + suffix,
            extra.replace("a-20", "a-99") + suffix,
        ]
        self.assertEqual(transfer.correlation(lines, self.report, "a"), (4, 28, 3, 1))
        self.assertEqual(transfer.correlation(lines, self.report, "b"), (4, 0, 0, 0))

    def test_missing_evidence_does_not_claim_an_overlap(self):
        for report in (None, {}, {"error": "cannot_compare"}, dict(self.report, only_b=["private"]),
                       dict(self.report, only_b=self.paths * 2), dict(self.report, only_a=""),
                       dict(self.report, files_b=0), dict(self.report, content_differs=[self.paths[1]]),
                       dict(self.report, files_a=72.0), dict(self.report, only_b=None)):
            with self.subTest(report=report):
                self.assertEqual(transfer.correlation(self.warnings, report, "a"), (28, None, None, None))

    def test_bounded_diagnosis_never_echoes_the_server_or_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"
            for data, expected in (
                (json.dumps(self.report), "28, missing=28, also_warned=28, missing_with_lookup_failure=0"),
                ('{"only_b":["secret"]}', "28, comparison unavailable"),
                ("not JSON secret", "28, comparison unavailable"),
                (None, "28, comparison unavailable"),
            ):
                if data is None:
                    path.unlink()
                else:
                    path.write_text(data)
                result = subprocess.run(
                    [sys.executable, str(Path(transfer.__file__)), "diagnose", "a", str(path)],
                    input="\n".join(self.warnings + ["raw secret"]),
                    text=True,
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.strip(), expected)
                self.assertFalse(result.stderr)

    def test_privacy_preserving_warning_counts(self):
        other = (
            "W1215 15:19:05.123412 filer_sink.go:133 replicate entry chunks /other/secret: copy private"
        )
        self.assertEqual(transfer.warning_count(self.warnings + self.warnings + [other]), 28)
        self.assertEqual(transfer.warning_count([other] * 29 + self.warnings[:2]), 2)
        extras = [
            self.warnings[0].replace("/b-23.txt", suffix)
            for suffix in ("/b-23.txt.bak", "/b-51.txt", "/b-2.txt", "/b-023.txt", "/b-1.txt")
        ]
        self.assertEqual(transfer.warning_count(extras), 0)


if __name__ == "__main__":
    unittest.main()
