"""A PUT while volume server B is stopped, on two fresh storage topologies."""

import hashlib
import http.client
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from sandbox import validate_run


def port(mapping):
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})\n?", mapping)
    if not match or int(match[1]) > 65535:
        raise ValueError("Expected a single loopback mapping")
    return int(match[1])


def chunk_id(doc, length):
    chunks = doc.get("chunks", [])
    if (
        ("Replication" in doc and doc["Replication"] != "001")
        or doc.get("FileSize") != length
        or len(chunks) != 1
        or chunks[0].get("size") != length
        or not re.fullmatch("[1-9][0-9]*,[0-9a-f]+", chunks[0].get("file_id", ""))
    ):
        raise ValueError("Expected one replicated volume chunk")
    return chunks[0]["file_id"]


def placed(doc, expected):
    found = [item.get("url") for item in doc.get("locations") or []]
    return len(found) == len(expected) and set(found) == expected


def initial_volumes(doc, fid):
    """SeaweedFS 3.85 allocates six writable volumes for two copies on a fresh master."""
    topology = doc.get("Topology") if isinstance(doc, dict) else None
    layouts = topology.get("Layouts") if isinstance(topology, dict) else None
    if not isinstance(layouts, list) or len(layouts) != 1 or not isinstance(layouts[0], dict):
        return ()
    layout = layouts[0]
    ids = layout.get("writables")
    if (
        layout.get("replication") != "001"
        or layout.get("collection") != ""
        or layout.get("ttl") != ""
        or not isinstance(ids, list)
        or len(ids) != 6
        or not all(type(vid) is int and vid > 0 for vid in ids)
        or len(set(ids)) != len(ids)
        or not re.fullmatch("[1-9][0-9]*,[0-9a-f]+", fid)
        or int(fid.split(",")[0]) not in ids
    ):
        return ()
    return tuple(sorted(ids))


def replication_error(code, body):
    try:
        error = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return False
    return (
        code == 500
        and isinstance(error, str)
        and "failed to find writable volumes" in error.lower()
        and re.search(r"(?:^|\s)replication:001(?:$|\s)", error) is not None
    )


def wait_for(check, reason, timeout=90):
    end = time.monotonic() + timeout
    while True:
        try:
            result = check()
            if result:
                return result
        except (ConnectionError, TimeoutError, http.client.HTTPException):
            pass
        if time.monotonic() >= end:
            raise RuntimeError("No confirmation of " + reason)
        time.sleep(0.5)


class Pair:
    def __init__(self, directory, mode, a, b):
        self.runtime, _ = validate_run(Path(directory), os.getppid())
        self.prefix = Path(directory).name
        if mode not in ("duet", "cluster"):
            raise ValueError("Unknown comparison case")
        self.cluster = mode == "cluster"
        self.names = {n: self.prefix + "-" + n for n in ("a", "b", "b-sync")}
        self.address = {n: str(ipaddress.IPv4Address(host)) + ":8080" for n, host in zip("ab", (a, b))}
        if self.address["a"] == self.address["b"]:
            raise ValueError("Expected two addresses")
        self.discover()

    def restart(self, stopped):
        for node in reversed(stopped):
            self.run("start", self.names[node])
        # Docker can assign a new host port when the same container restarts.
        self.discover()

    def discover(self):
        self.filer = self.mapping("a", 8888)
        if self.cluster:
            self.master = self.mapping("a", 9333)
            self.volumes = {n: self.mapping(n, 8080) for n in "ab"}
            if len({*self.volumes.values(), self.filer, self.master}) != 4:
                raise ValueError("Overlapping ports")
        else:
            self.peer = self.mapping("b", 8888)
            if self.peer == self.filer:
                raise ValueError("Expected two filers")

    def run(self, *argv):
        result = subprocess.run(
            [self.runtime, *argv],
            timeout=70,
            check=True,
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
        )
        return result.stdout

    def mapping(self, node, internal):
        return port(self.run("port", self.names[node], str(internal) + "/tcp"))

    def request(self, endpoint, path, data=None):
        # Only mapped loopback ports. No proxies, redirects or server-supplied URLs.
        conn = http.client.HTTPConnection("127.0.0.1", endpoint, timeout=45)
        try:
            if data is None:
                conn.request("GET", path)
            else:
                if self.cluster:
                    # 3.85 may omit the inherited policy from filer metadata.
                    # Also verify both locations and both raw volume reads.
                    path += "?replication=001"
                conn.request("PUT", path, data, {"Content-Type": "application/octet-stream"})
            resp = conn.getresponse()
            return resp.status, resp.read(1 << 20)
        finally:
            conn.close()

    def verify_copies(self, fid, data):
        for n in "ab":
            if self.request(self.volumes[n], "/" + fid) != (200, data):
                raise RuntimeError("Missing or different physical chunk on " + n)

    def locations(self, fid, nodes):
        status, body = self.request(self.master, "/dir/lookup?volumeId=" + fid.split(",")[0])
        return status == 200 and placed(json.loads(body), {self.address[n] for n in nodes})

    def ready_batch(self, fid):
        status, body = self.request(self.master, "/dir/status")
        if status != 200:
            return ()
        ids = initial_volumes(json.loads(body), fid)
        return ids if ids and all(self.locations(str(vid), "ab") for vid in ids) else ()

    def both(self, path, data):
        wait_for(lambda: self.request(self.filer, path) == (200, data), "file on A")
        if self.cluster:
            code, raw = self.request(self.filer, path + "?metadata=true")
            if code != 200:
                raise RuntimeError("File metadata unavailable")
            fid = chunk_id(json.loads(raw), len(data))
            wait_for(lambda: self.locations(fid, "ab"), "two registered locations")
            self.verify_copies(fid, data)
            return fid
        wait_for(lambda: self.request(self.peer, path) == (200, data), "file on B")

    def running(self, node):
        state = self.run("inspect", "--format", "{{.State.Running}}", self.names[node]).strip()
        if state not in ("true", "false"):
            raise RuntimeError("Unexpected runtime state")
        return state == "true"

    def exercise(self):
        base, during, after = [
            hashlib.shake_256(k).digest(262144) for k in (b"base", b"during", b"after")
        ]
        wait_for(lambda: self.request(self.filer, "/")[0] == 200, "filer readiness")
        wait_for(lambda: self.request(self.filer, "/base.bin", base)[0] in (200, 201), "initial upload")
        fid = self.both("/base.bin", base)
        print("Both copies of base.bin matched", flush=True)
        if self.cluster:
            # A correct first chunk can coexist with another volume still being
            # allocated. Do not race B's shutdown against that registration.
            batch = wait_for(lambda: self.ready_batch(fid), "initial 001 volume placement on A and B")
            print("Six initial 001 volumes registered on A and B", flush=True)
        stopped = ("b",) if self.cluster else ("b-sync", "b")
        for n in stopped:
            self.run("stop", "-t", "30", self.names[n])
            if self.running(n):
                raise RuntimeError("B still running")
        if self.cluster:
            wait_for(
                lambda: all(self.locations(str(vid), "a") for vid in batch),
                "only A registered for every initial 001 volume",
            )
        if self.request(self.filer, "/base.bin") != (200, base):
            raise RuntimeError("Cannot read the existing file on A")
        print("B stopped, A still reads base.bin", flush=True)
        code, body = self.request(self.filer, "/during.bin", during)
        if self.cluster:
            if not replication_error(code, body):
                raise RuntimeError(f"Unexpected 001 response {code} {body[:256]!r}")
            if self.request(self.filer, "/during.bin")[0] != 404:
                raise RuntimeError("Rejected upload still visible")
            print(f"001 PUT {code}, replication unavailable, path absent", flush=True)
        else:
            if code not in (200, 201) or self.request(self.filer, "/during.bin") != (200, during):
                raise RuntimeError("New local file unreadable")
            print(f"duet PUT {code}, local file matched", flush=True)
        if any(self.running(n) for n in stopped):
            raise RuntimeError("B restarted before verification")
        self.restart(stopped)
        self.both("/base.bin", base)
        if self.cluster:
            if self.request(self.filer, "/during.bin")[0] != 404:
                raise RuntimeError("Rejected path appeared on return")
        else:
            self.both("/during.bin", during)
        if self.request(self.filer, "/after.bin", after)[0] not in (200, 201):
            raise RuntimeError("Post-recovery write failed")
        self.both("/after.bin", after)
        print("After return, all accepted files matched on A and B", flush=True)


if __name__ == "__main__":
    try:
        Pair(*sys.argv[1:]).exercise()
    except (
        KeyError,
        RuntimeError,
        ValueError,
        OSError,
        http.client.HTTPException,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(f"Comparison failed: {exc}")
