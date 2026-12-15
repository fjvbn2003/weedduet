"""The transfer drill must not authorize any unrelated difference or print raw logs."""

import subprocess
import sys
import unittest
from pathlib import Path

import partial_transfer as transfer
from file_receipts import reviewed_digest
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
