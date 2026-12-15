"""Validate an exact synthetic gap without exposing raw filer logs."""

import json
import re
import sys
from pathlib import Path

from file_receipts import expected

PATHS = [f"/t02/b-{i}.txt" for i in range(23, 51)]
KNOWN = frozenset("/t02/" + name for name, _ in expected("t02"))
WARNING = re.compile(r"filer_sink\.go:\d+ replicate entry chunks (/t02/[ab]-\d+\.txt): ")


def warning_count(lines, paths=PATHS):
    observed = set()
    for line in lines:
        match = WARNING.search(line)
        if match and match[1] in paths:
            observed.add(match[1])
    return len(observed)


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
    elif len(args) == 3 and args[0] == "review":
        try:
            report = json.loads(Path(args[1]).read_text())
            plan = Path(args[2]).read_text().splitlines()
        except (ValueError, OSError):
            raise SystemExit("Cannot read the comparison or preview.") from None
        if not matches(report, plan):
            raise SystemExit("The gap or proposed copies differ from the fixture. Stopping.")
    else:
        raise SystemExit("Expected warnings, diagnose or review REPORT PREVIEW.")


if __name__ == "__main__":
    main(sys.argv[1:])
