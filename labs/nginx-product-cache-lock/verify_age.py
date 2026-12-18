"""Observe both fills and the final cache HIT across a public catalog price change."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
from threading import Event, Lock, Thread
from time import monotonic, sleep

from verify import TEMPLATE, nginx, port, render, require
from verify_timeout import AFTER, BEFORE, ROUTE

AGE, WAIT = "250ms", "10s"


def release_template(revision, versioned):
    # The gateway, never a query parameter or caller header, chooses the snapshot.
    key = "$scheme$proxy_host$request_uri"
    prefix = "$catalog_revision|" if versioned else ""
    cfg = TEMPLATE.replace("http {", "http {\n    map $host $catalog_revision { default " + revision + "; }")
    cfg = cfg.replace("error_log stderr warn;", "error_log stderr notice;")
    cfg = cfg.replace("root html;", "root html; add_header X-Lab-Revision $catalog_revision;")
    return cfg.replace("proxy_cache_key " + key + ";", f"""proxy_set_header X-Catalog-Revision $catalog_revision;
            proxy_cache_key "{prefix}{key}";
            add_header X-Lab-Revision $catalog_revision;
            add_header X-Lab-Worker $pid;""")


def read(proxy, path=ROUTE):
    client = HTTPConnection("127.0.0.1", proxy, timeout=8)
    try:
        # A client trying to select an arbitrary version must not change the origin request.
        client.request("GET", path, headers={"X-Catalog-Revision": "999"})
        response = client.getresponse()
        body = response.read()
        require(response.status == 200, (response.status, body))
        worker = response.getheader("X-Lab-Worker", "")
        if path == ROUTE:
            require(worker.isdigit() and int(worker) > 1, worker)
        return response.getheader("X-Lab-Revision"), response.getheader("X-Lab-Cache"), body, worker
    finally:
        client.close()


def reload_gateway(master, root, proxy, upstream, versioned):
    cfg = render(release_template("18", versioned), proxy, upstream, "on", AGE, WAIT)
    candidate = root / "next.conf"
    candidate.write_text(cfg)
    checked = subprocess.run([*master.args[:-1], candidate.name, "-t"],
                             capture_output=True, text=True, timeout=3)
    require(checked.returncode == 0, checked.stderr)
    candidate.replace(root / "nginx.conf")
    master.send_signal(signal.SIGHUP)
    deadline = monotonic() + 3
    while monotonic() < deadline:
        # Only one worker in this lab. Stop accepting on the old listener before probing.
        if ("gracefully shutting down" in (root / "nginx.log").read_text()
                and read(proxy, "/ready")[0] == "18"):
            return
        sleep(.03)
    raise AssertionError("new configuration did not become ready")


def wait_for_retirement(worker):
    # A fresh HIT should be checked after the original worker has finished its writes.
    deadline = monotonic() + 3
    while monotonic() < deadline:
        try:
            os.kill(int(worker), 0)
        except ProcessLookupError:
            return
        sleep(.03)
    raise AssertionError("original worker did not retire")


def exercise(binary, mode):
    reload = mode != "live"
    versioned = mode == "versioned"
    initial, current = ("17", "18") if reload else ("live", "live")
    first_read, release, changed = Event(), Event(), Event()
    gate = Lock()
    reads = []

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != ROUTE or self.headers.get_all("X-Catalog-Revision") not in (
                    ["live"], ["17"], ["18"]):
                self.send_error(404)
                return
            requested = self.headers["X-Catalog-Revision"]
            snapshot = requested
            if requested == "live":
                snapshot = "18" if changed.is_set() else "17"
            payload = {"17": BEFORE, "18": AFTER}[snapshot]
            with gate:
                reads.append((requested, snapshot))
                first = len(reads) == 1
            if first:
                first_read.set()
                if not release.wait(14):
                    self.send_error(504)
                    return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    with (tempfile.TemporaryDirectory(prefix="price-age-") as tmp,
          ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin):
        root, proxy = Path(tmp), port()
        thread = Thread(target=origin.serve_forever)
        thread.start()
        try:
            with (nginx(binary, root, proxy, origin.server_port, "on", age=AGE, timeout=WAIT,
                        template=release_template(initial, versioned)) as master,
                  ThreadPoolExecutor(max_workers=1) as clients):
                started = monotonic()
                leader = clients.submit(read, proxy)
                try:
                    require(first_read.wait(3), "first request never reached the origin")
                    changed.set()
                    if reload:
                        reload_gateway(master, root, proxy, origin.server_port, versioned)
                    second = read(proxy)
                    require(second[:3] == (current, "MISS", AFTER), second)
                    if not reload:
                        # A disabled lock would also permit two fills, but immediately.
                        elapsed = monotonic() - started
                        require(elapsed >= .22, f"second fill too early: {elapsed:.3f}s")
                    warm = read(proxy)
                    require(warm[:3] == (current, "HIT", AFTER), warm)
                    require(not leader.done() and len(reads) == 2, reads)
                finally:
                    release.set()
                old = leader.result(timeout=4)
                require(old[:3] == (initial, "MISS", BEFORE), old)
                if reload:
                    require(old[3] != second[3], "expected another worker after reload")
                    wait_for_retirement(old[3])
                final = read(proxy)
                expected = AFTER if versioned else BEFORE
                require(final[:3] == (current, "HIT", expected), final)
                require(reads == [(initial, "17"), (current, "18")], reads)
                price = 21900 if versioned else 19900
                print(f"PASS {mode}: MISS 21900, HIT 21900, late MISS 19900, final HIT {price}, origin=2")
        finally:
            release.set()
            origin.shutdown()
            thread.join(3)
            require(not thread.is_alive(), "origin still running")
    require(not root.exists(), "temporary cache still present")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    for mode in ("live", "reload", "versioned"):
        exercise(binary, mode)
