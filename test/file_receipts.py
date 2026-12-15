"""An independent record of expected Filer writes, with no server input."""

import hashlib
import json
import sys


def expected(scope):
    if scope in ("t02", "t11"):
        for side in ("a", "b"):
            for number in range(1, 51):
                yield f"{side}-{number}.txt", f"{side}{number}"
    elif scope in ("t04", "t05", "t07"):
        first, last, prefix = {"t04": (21, 200, "v"), "t05": (1, 300, "v"), "t07": (1, 2000, "n")}[scope]
        for number in range(first, last + 1):
            yield f"f-{number}.txt", f"{prefix}{number}"
    else:
        raise ValueError("unknown fixture")


def reviewed_digest(scope):
    data = [["root", "/" + scope]]
    for name, body in sorted(expected(scope)):
        value = hashlib.sha256(body.encode("ascii")).hexdigest()
        data.append(["file", f"/{scope}/{name}", len(body), value])
    lines = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in data)
    return hashlib.sha256(("weedduet-tree-v1\n" + lines).encode("ascii")).hexdigest()


if __name__ == "__main__":
    print(reviewed_digest(sys.argv[1]))
