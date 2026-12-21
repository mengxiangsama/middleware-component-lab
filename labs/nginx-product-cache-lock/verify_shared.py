"""Two independent NGINX ingresses read the same committed public price release."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread

from verify import nginx, port, request, require
from verify_timeout import ROUTE
from verify_pool import (PRICES, cache_config, expected, fetch, ingress, origin_handler,
                         preflight, public_pair)

SHARED = Path(__file__).with_name("shared-edge.conf.template").read_text()
UNAVAILABLE = b"price unavailable"


def current(path):
    # Never create an empty replacement during an outage. Close before replying.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
        row = db.execute("SELECT revision FROM catalog WHERE id = 1").fetchone()
        if row is None or str(row[0]) not in PRICES:
            raise ValueError("unapproved price release")
        return str(row[0])


def publish(path, nodes, base, candidate, barrier=None):
    if candidate not in PRICES or base not in PRICES or int(candidate) <= int(base):
        return "invalid"
    # Only immutable, pre-approved snapshots are eligible. No database lock
    # during the per-cache HTTP probes or warmup.
    ok, _ = preflight(nodes, candidate)
    if not ok:
        return "not-ready"
    if barrier is not None:
        barrier.wait(timeout=3)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)) as db:
        with db:
            changed = db.execute(
                "UPDATE catalog SET revision = ? WHERE id = 1 AND revision = ? AND revision < ?",
                (int(candidate), int(base), int(candidate)),
            ).rowcount
    if changed:
        return "switched"
    return "already-current" if current(path) == candidate else "stale"


class Selector:
    """One private read endpoint per ingress. Fault controls are test-only."""
    def __init__(self, path):
        self.path = path
        self.calls = 0
        self.mode = "normal"
        self.pinned = Event()
        self.resume = Event()

    def handler(self):
        source = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if (self.path != "/active" or "X-Catalog-Revision" in self.headers
                        or "X-Release-Probe" in self.headers):
                    self.send_error(400)
                    return
                source.calls += 1
                try:
                    revision = current(source.path)
                except (sqlite3.Error, ValueError):
                    self.send_error(503)
                    return
                mode = source.mode
                if mode == "hold":
                    source.pinned.set()
                    if not source.resume.wait(timeout=3):
                        self.send_error(504)
                        return
                self.send_response(204)
                if mode != "empty":
                    self.send_header("X-Catalog-Revision", "999" if mode == "unknown" else revision)
                self.end_headers()

            def log_message(self, *_):
                pass

        return Handler


def serve(stack, handler):
    server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    stack.callback(thread.join, 3)
    stack.callback(server.shutdown)
    return server


def check_public(entry, status, body):
    conn = HTTPConnection("127.0.0.1", entry, timeout=4)
    try:
        conn.request("GET", ROUTE, headers={"X-Catalog-Revision": "17", "X-Release-Probe": "1"})
        response = conn.getresponse()
        require(response.getheader("Cache-Control") == "no-store", "public response could be cached again")
        require((response.status, response.read()) == (status, body), "wrong public response")
    finally:
        conn.close()


def exercise(binary):
    with TemporaryDirectory(prefix="shared-price-") as tmp, ExitStack() as stack:
        root = Path(tmp).resolve()
        path = root / "catalog.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE catalog(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)")
            db.execute("INSERT INTO catalog VALUES (1, 17)")
        missing, wrong, calls = set(), set(), Counter()
        origin = serve(stack, origin_handler(missing, wrong, calls)).server_port

        def start(name, upstream, template):
            directory = root / name
            directory.mkdir()
            listener = port()
            stack.enter_context(nginx(binary, directory, listener, upstream, "on", template=template))
            (directory / "html" / "unavailable").write_bytes(UNAVAILABLE)
            return listener

        nodes = {n: start(n, origin, cache_config(n)) for n in ("A", "B")}
        for version in ("17", "18"):
            require(preflight(nodes, version)[0], "warmup failed")

        # Even with the same cache pool, separately configured ingresses can disagree.
        left = start("fixed-left", origin, ingress(nodes, "18"))
        right = start("fixed-right", origin, ingress(nodes, "17"))
        public_pair(left, dict.fromkeys(nodes, "18"))
        public_pair(right, dict.fromkeys(nodes, "17"))
        print("Independent: left A/B HIT 21900 -> right A/B HIT 19900")

        selectors = [Selector(path), Selector(path)]
        template = SHARED.replace("__A__", str(nodes["A"])).replace("__B__", str(nodes["B"]))
        readers = [serve(stack, selector.handler()) for selector in selectors]
        entries = [start(f"entry-{i}", reader.server_port, template)
                   for i, reader in enumerate(readers)]

        def pair(i, rev):
            count = selectors[i].calls
            before = calls.copy()
            public_pair(entries[i], dict.fromkeys(nodes, rev))
            require(selectors[i].calls == count + 2, "must select once per request, including HIT")
            require(calls == before, "unexpected new price fetch")

        def rejected(i):
            count = selectors[i].calls
            before = calls.copy()
            reply = fetch(entries[i], "17")
            require(reply.status == 503 and reply.body == UNAVAILABLE and not reply.node, reply)
            require(selectors[i].calls == count + 1 and calls == before, "unexpected fallback")

        for i in (0, 1):
            pair(i, "17")
            require(request(entries[i], "/_active")[0] == 404, "private selector exposed")
        missing.add(("B", "18"))
        require(publish(path, nodes, "17", "18") == "not-ready", "warm cache concealed missing price")
        missing.clear()
        wrong.add(("B", "18"))
        require(publish(path, nodes, "17", "18") == "not-ready", "wrong amount accepted")
        wrong.clear()
        for i in (0, 1):
            pair(i, "17")
        print("Preflight: missing and wrong 18 rejected, both entries kept 17")

        # Freeze one reply after it read 17. The writer can commit while it waits.
        first = selectors[0]
        first.mode = "hold"
        with ThreadPoolExecutor(3) as pool:
            late = pool.submit(fetch, entries[0])
            try:
                require(first.pinned.wait(timeout=2), "request did not pin the old price")
                barrier = Barrier(2)
                jobs = [pool.submit(publish, path, nodes, "17", "18", barrier) for _ in range(2)]
                outcomes = sorted(job.result(timeout=4) for job in jobs)
                require(outcomes == ["already-current", "switched"], outcomes)
                pair(1, "18")
            finally:
                first.mode = "normal"
                first.resume.set()
            result = late.result(timeout=4)
            require(result.node in nodes and result == expected(result.node, "17"), result)
        for i in (0, 1):
            pair(i, "18")
        print("Race: one switch, one replay; right HIT 21900, delayed left HIT 19900, all new reads 21900")

        for mode in ("empty", "unknown"):
            first.mode = mode
            rejected(0)
            pair(1, "18")
        first.mode = "normal"
        with closing(sqlite3.connect(path)) as blocked:
            blocked.execute("BEGIN EXCLUSIVE")
            try:
                for i in (0, 1):
                    rejected(i)
            finally:
                blocked.rollback()
        for i in (0, 1):
            pair(i, "18")
        print("Selection: missing/unknown header 503 on left; DB locked 503 on both, restored HIT 21900")

        # A higher number alone does not authorize a writer still based on 17.
        require(publish(path, nodes, "17", "19") == "stale", "stale base advanced release")
        require(current(path) == "18", "stale base changed current revision")
        check_public(entries[0], 200, PRICES["18"])
        require(publish(path, nodes, "18", "19") == "switched", "rollback failed")
        require(publish(path, nodes, "17", "18") == "stale", "late writer overwrote rollback")
        require(publish(path, nodes, "19", "17") == "invalid", "revision reused")
        require(current(path) == "19", "lost rollback")
        for i in (0, 1):
            pair(i, "19")
        print("Rollback: stale 17->19 rejected, both entries A/B HIT 19=19900, late 17->18 rejected")

        readers[0].shutdown()
        readers[0].server_close()
        before = calls.copy()
        check_public(entries[0], 503, UNAVAILABLE)
        pair(1, "19")
        require(calls == before, "reader outage leaked through to the origin")
        print("Left selector offline: left 503, right HIT 19, no extra price reads; 200/503 no-store")
    require(not root.exists(), "temporary price fixture remains")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    print("SQLite", sqlite3.sqlite_version)
    exercise(binary)
