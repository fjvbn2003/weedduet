"""SigV4 requests for the disposable pair in t10. No external SDK or static test credentials."""

import hashlib
import hmac
import http.client
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BUCKET = "/orders"
FIRST = BUCKET + "/one"
SECOND = BUCKET + "/two"
THIRD = BUCKET + "/three"
BODY = b"\0invoice\n\xff" * 8192


def signature(method, path, host, body, creds):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-date": stamp, "x-amz-content-sha256": payload}
    names = sorted(headers)
    signed = ";".join(names)
    fields = "".join(name + ":" + headers[name] + "\n" for name in names)
    uri, _, params = path.partition("?")
    request = "\n".join([method, uri, params, fields, signed, payload])
    date = stamp[:8]
    scope = date + "/us-east-1/s3/aws4_request"
    algorithm = "AWS4-HMAC-SHA256"
    text = "\n".join([algorithm, stamp, scope, hashlib.sha256(request.encode()).hexdigest()])
    key = ("AWS4" + creds["secretKey"]).encode()
    for item in scope.split("/"):
        key = hmac.new(key, item.encode(), "sha256").digest()
    digest = hmac.new(key, text.encode(), "sha256").hexdigest()
    headers["authorization"] = (
        f"{algorithm} Credential={creds['accessKey']}/{scope}, SignedHeaders={signed}, Signature={digest}"
    )
    return headers


def exercise(stage, paths, hosts):
    creds = {
        side: json.loads(paths[side].read_text())["identities"][0]["credentials"][0] for side in "ab"
    }
    if creds["a"]["accessKey"] == creds["b"]["accessKey"]:
        raise RuntimeError("expected separate credentials")

    def request(side, method, path, expected, body=b"", who=None, value=None, wait=False):
        host = hosts[side]
        deadline = time.monotonic() + (75 if wait else 0)
        while True:
            headers = (
                {} if who == "anonymous" else signature(method, path, host, body, creds[who or side])
            )
            client = http.client.HTTPConnection(host, timeout=20)
            try:
                client.request(method, path, body if method == "PUT" else None, headers)
                with client.getresponse() as reply:
                    data = reply.read(128 * 1024)
                    code = reply.status
            finally:
                client.close()
            if code == expected and (value is None or data == value):
                break
            if time.monotonic() >= deadline or code not in (404, 503):
                raise RuntimeError(
                    f"{side} {method} {path} expected {expected} and matching data, got {code}"
                )
            time.sleep(0.5)

    if stage == "before":
        for side in "ab":
            request(side, "GET", "/", 403, who="anonymous")
            request(side, "PUT", FIRST, 403, BODY, who="anonymous")
            request(side, "PUT", "/unrelated/object", 403, BODY)
            request(side, "PUT", "/new-bucket", 403)
        request("a", "PUT", FIRST, 200, BODY)
        request("b", "GET", FIRST, 200, value=BODY, wait=True)
        for side in "ab":
            request(side, "GET", FIRST, 403, who="anonymous")
            request(side, "GET", FIRST, 403, who="b" if side == "a" else "a")
            request(side, "GET", BUCKET + "?list-type=2&max-keys=2", 200)
        request("b", "PUT", FIRST, 403, b"replaced")
        request("b", "DELETE", FIRST, 403)
    elif stage == "cut":
        request("b", "GET", "/", 403, who="anonymous")
        request("a", "PUT", SECOND, 200, b"new")
        request("b", "GET", FIRST, 200, value=BODY)
        request("b", "GET", SECOND, 404)
        request("b", "PUT", SECOND, 403, b"rejected")
        request("b", "DELETE", FIRST, 403)
        request("b", "GET", FIRST, 200, value=BODY)
    elif stage == "restored":
        for side in "ab":
            request(side, "GET", FIRST, 200, value=BODY)
            request(side, "GET", SECOND, 200, value=b"new", wait=True)
        request("b", "PUT", FIRST, 403, b"denied")
        request("b", "DELETE", FIRST, 403)
    elif stage in ("frozen", "handoff"):
        for side in "ab":
            request(side, "GET", FIRST, 200, value=BODY)
            request(side, "GET", SECOND, 200, value=b"new")
            if side == "a" or stage == "handoff":
                old = paths[side].with_suffix(".old")
                creds["old"] = json.loads(old.read_text())["identities"][0]["credentials"][0]
                request(side, "GET", FIRST, 403, who="old")
                request(side, "PUT", THIRD, 403, b"old", who="old")
            if side == "a" or stage == "frozen":
                request(side, "PUT", THIRD, 403, b"denied")
                request(side, "DELETE", FIRST, 403)
        if stage == "handoff":
            request("b", "PUT", THIRD, 200, b"third")
            for side in "ba":
                request(side, "GET", THIRD, 200, value=b"third", wait=True)
    else:
        raise ValueError("unknown stage")


if __name__ == "__main__":
    phase, root, port_a, port_b = sys.argv[1:]
    exercise(
        phase,
        {s: Path(root) / ("app-" + s + ".json") for s in "ab"},
        {"a": "127.0.0.1:" + port_a, "b": "127.0.0.1:" + port_b},
    )
