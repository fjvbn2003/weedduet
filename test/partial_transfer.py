"""Validate an exact synthetic gap without exposing raw filer logs."""

import json
import re
import sys
from pathlib import Path

from file_receipts import expected

PATHS = [f"/t02/b-{i}.txt" for i in range(23, 51)]
KNOWN = frozenset("/t02/" + name for name, _ in expected("t02"))
WARNING = re.compile(r"filer_sink\.go:\d+ replicate entry chunks (/t02/[ab]-\d+\.txt): ")


def warning_paths(lines, paths):
    observed, unresolved = set(), set()
    for line in lines:
        match = WARNING.search(line)
        if match and match[1] in paths:
            observed.add(match[1])
            if ": dial tcp: lookup " in line[match.end():] and line.rstrip().endswith(": no such host"):
                unresolved.add(match[1])
    return observed, unresolved


def warning_count(lines, paths=PATHS):
    return len(warning_paths(lines, paths)[0])


def read_report(filename):
    try:
        return json.loads(Path(filename).read_bytes())
    except (ValueError, OSError):
        return None


def counts(report):
    keys = ("files_a", "files_b")
    if isinstance(report, dict) and all(type(report.get(k)) is int and 0 <= report[k] <= len(KNOWN) for k in keys):
        return report["files_a"], report["files_b"]
    return None


def split(report):
    """The cut must leave exactly the original 50 paths readable on each side."""
    return counts(report) == (50, 50) and report == {
        "files_a": 50,
        "files_b": 50,
        "only_a": sorted(p for p in KNOWN if p.startswith("/t02/a-")),
        "only_b": sorted(p for p in KNOWN if p.startswith("/t02/b-")),
        "kind_mismatch": [],
        "content_differs": [],
        "unreadable_a": [],
        "unreadable_b": [],
    }


def correlation(lines, report, side):
    """Count distinct warning paths that also lack a local copy in this read."""
    observed, unresolved = warning_paths(lines, KNOWN)
    unavailable = (len(observed), None, None, None)
    totals = counts(report)
    if totals is None or side not in ("a", "b"):
        return unavailable
    # Only interpret the exact, otherwise clean, 100-file exercise.
    other = {"kind_mismatch", "content_differs", "unreadable_a", "unreadable_b"}
    if set(report) != other | {"only_a", "only_b", "files_a", "files_b"} or any(report[k] != [] for k in other):
        return unavailable
    missing = {}
    for site, key, count in zip("ab", ("only_b", "only_a"), totals):
        paths = report[key]
        if not isinstance(paths, list) or not all(isinstance(p, str) and p in KNOWN for p in paths):
            return unavailable
        missing[site] = set(paths)
        if len(paths) != len(missing[site]) or count + len(paths) != len(KNOWN):
            return unavailable
    if missing["a"] & missing["b"]:
        return unavailable
    return len(observed), len(missing[side]), len(missing[side] & observed), len(missing[side] & unresolved)


def matches(report, plan):
    expected = {
        "files_a": 72,
        "files_b": 100,
        "only_a": [],
        "only_b": PATHS,
        "kind_mismatch": [],
        "content_differs": [],
        "unreadable_a": [],
        "unreadable_b": [],
    }
    return (
        report == expected
        and type(report["files_a"]) is int
        and type(report["files_b"]) is int
        and plan
        == [
            "28 missing files, 84 bytes to copy",
            *(f'B -> A  "{p}"' for p in PATHS),
            "Preview only. Freeze all writers before using --apply.",
        ]
    )


def main(args):
    if args == ["warnings"]:
        print(warning_count(sys.stdin))
    elif args == ["diagnose"]:
        print(warning_count(sys.stdin, KNOWN))
    elif len(args) == 2 and args[0] == "split":
        if not split(read_report(args[1])):
            raise SystemExit("Expected exactly 50 readable, distinct paths on each side.")
    elif len(args) == 2 and args[0] == "summary":
        totals = counts(read_report(args[1]))
        print("  files_a=%d files_b=%d" % totals if totals else "  File counts unavailable")
    elif len(args) == 3 and args[0] == "diagnose" and args[1] in ("a", "b"):
        warned, missing, both, lookup = correlation(sys.stdin, read_report(args[2]), args[1])
        if missing is None:
            print(f"{warned}, comparison unavailable")
        else:
            print(f"{warned}, missing={missing}, also_warned={both}, missing_with_lookup_failure={lookup}")
    elif len(args) == 3 and args[0] == "review":
        try:
            report = json.loads(Path(args[1]).read_text())
            plan = Path(args[2]).read_text().splitlines()
        except (ValueError, OSError):
            raise SystemExit("Cannot read the comparison or preview.") from None
        if not matches(report, plan):
            raise SystemExit("The gap or proposed copies differ from the fixture. Stopping.")
    else:
        raise SystemExit("Expected warnings, diagnose [a|b REPORT], split REPORT, summary REPORT or review REPORT PREVIEW.")


if __name__ == "__main__":
    main(sys.argv[1:])
