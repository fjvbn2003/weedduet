#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
"""Compute a weedduet-tree-v1 reference from a trusted, offline POSIX directory."""

import argparse
import hashlib
import json
import os
import stat
import sys


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def check_path(path):
    path.encode("utf-8", errors="strict")
    if path != "/" and (
        not path.startswith("/")
        or any(p in ("", ".", "..") for p in path[1:].split("/"))
        or (path + "/").startswith(("/.weedduet/", "/topics/.system/"))
    ):
        raise ValueError("expected an absolute application directory")


def review(directory, root, minimum, budget):
    if root != "/" and root.endswith("/"):
        if root == "//":
            raise ValueError("invalid scope")
        root = root[:-1]
    check_path(root)
    if min(minimum, budget) < 0:
        raise ValueError("limits must be nonnegative")
    hashes, sizes = {}, {}

    def scan(fd, path, snapshot, read):
        nonlocal remaining
        before = os.fstat(fd)
        snapshot[path] = fingerprint(before)
        for name in sorted(os.listdir(fd)):
            key = path.rstrip("/") + "/" + name
            check_path(key)
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            folder = stat.S_ISDIR(info.st_mode)
            if not folder and not stat.S_ISREG(info.st_mode):
                raise ValueError("links and special files are not part of a reviewable file tree")
            flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if folder else os.O_NONBLOCK)
            child = os.open(name, flags, dir_fd=fd)
            try:
                snapshot[key] = fingerprint(info)
                if fingerprint(os.fstat(child)) != snapshot[key]:
                    raise ValueError("entry changed before open")
                if folder:
                    scan(child, key, snapshot, read)
                elif read:
                    remaining -= info.st_size
                    if remaining < 0:
                        raise ValueError("file bytes exceed --max-bytes")
                    digest = hashlib.sha256()
                    left = info.st_size
                    while left:
                        block = os.read(child, min(left, 1 << 20))
                        if not block:
                            raise ValueError("file changed during scan")
                        left -= len(block)
                        digest.update(block)
                    if os.read(child, 1):
                        raise ValueError("file changed during scan")
                    hashes[key] = digest.hexdigest()
                    sizes[key] = info.st_size
                if fingerprint(os.fstat(child)) != snapshot[key]:
                    raise ValueError("entry changed during scan")
            finally:
                os.close(child)
        if fingerprint(os.fstat(fd)) != fingerprint(before):
            raise ValueError("directory changed during scan")

    first, second = {}, {}
    remaining = budget
    for snapshot in (first, second):
        fd = os.open(os.path.abspath(directory), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            scan(fd, root, snapshot, snapshot is first)
        finally:
            os.close(fd)
    if first != second:
        raise ValueError("directory changed during scan")
    if len(hashes) < minimum:
        raise ValueError("fewer files than --min-files")
    tree = hashlib.sha256(b"weedduet-tree-v1\n")

    def record(row):
        tree.update(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")

    record(["root", root])
    for key in sorted(first):
        if key != root:
            record(["file", key, sizes[key], hashes[key]] if key in hashes else ["dir", key, 0, ""])
    return {
        "schema": 1,
        "path": root,
        "files": len(hashes),
        "bytes": budget - remaining,
        "directories": len(first) - len(hashes) - 1,
        "tree_sha256": tree.hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", help="immutable local source of truth")
    parser.add_argument("--path", required=True, help="absolute application directory on the filers")
    parser.add_argument("--min-files", type=int, default=1)
    parser.add_argument("--max-bytes", type=int, default=1 << 30)
    opts = parser.parse_args()
    try:
        result = review(opts.directory, opts.path, opts.min_files, opts.max_bytes)
    except (OSError, ValueError, RecursionError) as exc:
        print("Cannot produce a reference: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
