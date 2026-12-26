#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
"""Clients and stopwatches for test/routing.sh.

  balancer.py fill SRC DST "OLD=>NEW*COUNT"...  copy an example, replacing addresses and ports, each exactly COUNT times
  balancer.py answers SECONDS PATH WANT A B      poll PATH on the `serve` at A and B until a, b, none or both answer 200
  balancer.py answer SECONDS PATH CODE A         poll PATH on the `serve` at A until it answers CODE
  balancer.py steady SECONDS PATH WANT A B       fail as soon as A and B do not answer WANT for SECONDS
  balancer.py reason SECONDS PATH WORD A         poll PATH on the `serve` at A until its 503 names WORD
  balancer.py clients PORT SOCKET LOG            one PUT on a new connection after another, logged until LOG.stop exists
  balancer.py hold PORT LOG                      one connection that stays open and reads, logged until it is closed
  balancer.py goes LOG SECONDS WANT              wait until every write of the last 3 s ended as WANT
  balancer.py moved LOG SINCE OLD NEW            when the writes in a `clients` log moved from OLD to NEW
  balancer.py only LOG SINCE WANT                fail if a write since SINCE ended in another way than WANT
  balancer.py event LOG SINCE WORD SECONDS       wait for a line of a `hold` log

Times are milliseconds since the epoch in the logs and since SINCE in the output.
Exit status 1 means that it did not happen; the output then says what was seen.
"""
import collections
import csv
import http.client
import os
import socket
import sys
import time

STEADY = 3                  # seconds a result has to stay before it counts
SERVERS = {"node_a": "a", "node_b": "b"}
FILE = "/routing/client"


def ms():
    return int(time.time() * 1000)


def endpoint(text):
    host, port = text.rsplit(":", 1)
    return host.strip("[]"), int(port)


# ---------------------------------------------------------------- examples

def fill(text, changes):
    """TEXT with every "OLD=>NEW*COUNT" applied. Another number of hits means the example changed."""
    for change in changes:
        old, rest = change.split("=>", 1)
        new, count = rest.rsplit("*", 1)
        if text.count(old) != int(count):
            raise ValueError("%r is in the example %d times, not %s" % (old, text.count(old), count))
        text = text.replace(old, new)
    return text


def cmd_fill(source, target, *changes):
    with open(source, encoding="utf-8") as f:
        text = f.read()
    try:
        text = fill(text, changes)
    except ValueError as e:
        print("%s: %s" % (source, e))
        return 1
    with open(target, "w", encoding="utf-8") as f:
        f.write(text)
    return 0


# ---------------------------------------------------------------- answers of `serve`

def ask(address, path):
    """(status, body). Status 0 is no answer at all: a `serve` that died must not pass for one that says 503."""
    c = http.client.HTTPConnection(*endpoint(address), timeout=3)
    try:
        c.request("GET", path)
        r = c.getresponse()
        return r.status, r.read().decode("ascii", "replace").strip()
    except (OSError, http.client.HTTPException):
        return 0, "no answer"
    finally:
        c.close()


def poll(seconds, look):
    """Call LOOK until its first value is true. Prints the milliseconds, or what was seen last."""
    t0 = time.monotonic()
    while True:
        good, text = look()
        if good:
            print(int((time.monotonic() - t0) * 1000))
            return 0
        if time.monotonic() - t0 > float(seconds):
            print(text)
            return 1
        time.sleep(0.05)


def both(path, want, a, b):
    got = ask(a, path), ask(b, path)
    name = {(200, 503): "a", (503, 200): "b", (503, 503): "none", (200, 200): "both"}.get((got[0][0], got[1][0]))
    return name == want, "%s: A %d %s, B %d %s" % ((path,) + got[0] + got[1])


def cmd_answers(seconds, path, want, a, b):
    return poll(seconds, lambda: both(path, want, a, b))


def cmd_answer(seconds, path, code, address):
    def look():
        got = ask(address, path)
        return got[0] == int(code), "%s: %d %s" % ((path,) + got)
    return poll(seconds, look)


def cmd_reason(seconds, path, word, address):
    def look():
        got = ask(address, path)
        return got[0] == 503 and word in got[1].split(), "%s: %d %s" % ((path,) + got)
    return poll(seconds, look)


def cmd_steady(seconds, path, want, a, b):
    end, asked = time.monotonic() + float(seconds), 0
    while time.monotonic() < end:
        good, text = both(path, want, a, b)
        asked += 1
        if not good:
            print("%s (after %d answers as wanted)" % (text, asked - 1))
            return 1
        time.sleep(0.05)
    print("%d answers from each" % asked)
    return 0


# ---------------------------------------------------------------- clients of the balancer

def sessions(path):
    """How many sessions HAProxy has given to each server so far."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3)
        s.connect(path)
        s.sendall(b"show stat\n")
        text = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            text += chunk
    rows = csv.DictReader(text.decode("ascii", "replace").lstrip("# ").splitlines())
    return {SERVERS[r["svname"]]: int(r["stot"] or 0) for r in rows if r["svname"] in SERVERS}


def attempt(port, stats):
    """How one new connection ends: a or b (the server that took the write), a:500, closed, refused or timeout."""
    before = sessions(stats)
    c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=2)
    try:
        c.request("PUT", FILE, str(ms()))
        r = c.getresponse()
        r.read()
        code = r.status
    except socket.timeout:
        return "timeout"
    except ConnectionRefusedError:
        return "refused"
    except (OSError, http.client.HTTPException):
        return "closed"
    finally:
        c.close()
    after = sessions(stats)
    took = [name for name in after if after[name] != before.get(name)]
    name = took[0] if len(took) == 1 else "unclear"
    return name if code in (200, 201) else "%s:%d" % (name, code)


def cmd_clients(port, stats, log):
    with open(log, "w", buffering=1) as f:
        while not os.path.exists(log + ".stop"):
            began = ms()
            try:
                got = attempt(port, stats)
            except (OSError, KeyError, ValueError) as e:
                got = "nostats:" + type(e).__name__
            f.write("%d %d %s\n" % (began, ms(), got))
            time.sleep(0.05)
    return 0


def cmd_hold(port, log):
    with open(log, "w", buffering=1) as f:
        c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=60)
        try:
            c.request("GET", "/?limit=1", headers={"Accept": "application/json"})
            c.getresponse().read()
            f.write("%d open\n" % ms())
            # Nothing is due now, so the end of the stream is the balancer closing the session.
            c.sock.settimeout(120)
            end = "unexpected" if c.sock.recv(1) else "closed"
            f.write("%d %s\n" % (ms(), end))
        except socket.timeout:
            f.write("%d timeout\n" % ms())
        except (OSError, http.client.HTTPException, AttributeError):
            f.write("%d closed\n" % ms())
    return 0


def read_clients(log, since=0):
    rows = []
    if os.path.exists(log):
        with open(log) as f:
            for line in f:
                part = line.split()
                if line.endswith("\n") and len(part) == 3 and int(part[1]) >= int(since):
                    rows.append((int(part[0]), int(part[1]), part[2]))
    return rows


def tally(rows):
    seen = collections.Counter(r[2] for r in rows)
    return ", ".join("%s %d times" % pair for pair in sorted(seen.items())) or "nothing"


def cmd_goes(log, seconds, want):
    began = ms()

    def look():
        # Only what started after this command, so that an old state cannot pass for the new one.
        rows = [r for r in read_clients(log, ms() - STEADY * 1000) if r[0] >= began]
        good = ms() - began > STEADY * 1000 and rows and all(r[2] == want for r in rows)
        return good, "wanted %s, the last %d s saw %s" % (want, STEADY, tally(rows))
    return poll(seconds, look)


def moved(rows, since, old, new):
    """(True, a sentence) if the accepted writes went from OLD to NEW and never back."""
    since = int(since)
    first = next((r for r in rows if r[2] == new), None)
    if not first:
        return False, "no write was accepted by %s; saw %s" % (new, tally(rows))
    late = [r for r in rows if r[2] == old and r[0] > first[1]]
    if late:
        return False, "%s accepted %d writes after %s had accepted one" % (old, len(late), new)
    before = [r for r in rows if r[2] == old]
    last = before[-1][1] if before else since
    return True, ("last write accepted by %s at %+d ms, first by %s at %+d ms, gap %d ms; new connections in between: %s"
                  % (old, last - since, new, first[1] - since, first[1] - last,
                     tally([r for r in rows if r[1] > last and r[1] < first[1]])))


def cmd_moved(log, since, old, new):
    good, text = moved(read_clients(log, since), since, old, new)
    print(text)
    return 0 if good else 1


def cmd_only(log, since, want):
    rows = [r for r in read_clients(log, since) if r[0] >= int(since)]
    print(tally(rows))
    return 0 if rows and all(r[2] == want for r in rows) else 1


def cmd_event(log, since, word, seconds):
    end = time.monotonic() + float(seconds)
    text = ""
    while True:
        if os.path.exists(log):
            with open(log) as f:
                text = f.read()
            for line in text.splitlines():
                when, what = line.split(" ", 1)
                if what == word and int(when) >= int(since):
                    print(int(when) - int(since))
                    return 0
        if time.monotonic() > end:
            print("no '%s' in: %s" % (word, "; ".join(text.splitlines()[-4:]) or "nothing"))
            return 1
        time.sleep(0.05)


def main(args):
    commands = {name[4:]: f for name, f in globals().items() if name.startswith("cmd_")}
    if not args or args[0] not in commands:
        print(__doc__)
        return 2
    return commands[args[0]](*args[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
