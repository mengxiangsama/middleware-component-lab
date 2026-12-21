"""Public catalog through one ingress and two independent NGINX caches."""
import argparse
from collections import Counter
from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from typing import NamedTuple

from verify import TEMPLATE, nginx, port, render, require
from verify_age import wait_for_retirement
from verify_timeout import AFTER, BEFORE, ROUTE


EDGE = Path(__file__).with_name("edge.conf.template").read_text()
PRICES = {"17": BEFORE, "18": AFTER, "19": BEFORE}


def cache_config(node, pinned=None):
    # Negative control: each cache chooses its own release. Otherwise only
    # the trusted ingress and the private deployment probe may send this header.
    rule = "default " + pinned + ";" if pinned else "default invalid; 17 17; 18 18; 19 19;"
    version = pinned or "pool"
    cfg = TEMPLATE.replace("http {", "http {\n    map $http_x_catalog_revision $revision { " + rule + " }")
    cfg = cfg.replace("root html;", f"root html; add_header X-Lab-Config {version}; add_header X-Lab-Worker $pid;")
    return cfg.replace("proxy_cache_key $scheme$proxy_host$request_uri;", f"""
            proxy_cache_key "$revision|$scheme$proxy_host$request_uri";
            proxy_set_header X-Catalog-Revision $revision;
            proxy_set_header X-Lab-Node {node};
            proxy_cache_bypass $http_x_release_probe;
            proxy_no_cache $http_x_release_probe;
            add_header X-Lab-Node {node} always;
            add_header X-Lab-Selected $revision always;""")


def ingress(nodes, revision):
    return (EDGE.replace("__A__", str(nodes["A"])).replace("__B__", str(nodes["B"]))
            .replace("__RELEASE__", revision))


class Result(NamedTuple):
    status: int
    node: str
    selected: str
    snapshot: str
    cache: str
    body: bytes


def fetch(proxy, revision="999", probe=True):
    # Public requests always try to override BOTH settings. The edge strips them.
    headers = {"X-Catalog-Revision": revision}
    if probe:
        headers["X-Release-Probe"] = "1"
    conn = HTTPConnection("127.0.0.1", proxy, timeout=4)
    try:
        conn.request("GET", ROUTE, headers=headers)
        response = conn.getresponse()
        return Result(response.status, response.getheader("X-Lab-Node"),
                      response.getheader("X-Lab-Selected"), response.getheader("X-Snapshot"),
                      response.getheader("X-Lab-Cache"), response.read())
    finally:
        conn.close()


def ready(proxy):
    conn = HTTPConnection("127.0.0.1", proxy, timeout=3)
    try:
        conn.request("GET", "/ready")
        response = conn.getresponse()
        require(response.status == 200 and response.read() == b"cache-lock-lab", "bad readiness")
        worker = response.getheader("X-Lab-Worker", "")
        require(worker.isdigit() and int(worker) > 1, worker)
        return response.getheader("X-Lab-Config"), worker
    finally:
        conn.close()


def switch(master, root, proxy, upstream, template, revision):
    # Private fixture, one worker per master. Validate before replacing the file.
    old, worker = ready(proxy)
    require(old != revision and master.poll() is None, "expected a live previous release")
    candidate = root / "next.conf"
    candidate.write_text(render(template, proxy, upstream, "on", "5s", "5s"))
    checked = subprocess.run([*master.args[:-1], candidate.name, "-t"],
                             capture_output=True, text=True, timeout=4)
    require(checked.returncode == 0, checked.stderr)
    candidate.replace(root / "nginx.conf")
    master.send_signal(signal.SIGHUP)
    wait_for_retirement(worker)
    deadline = monotonic() + 3
    while monotonic() < deadline:
        current, pid = ready(proxy)
        if current == revision and pid != worker:
            return
        sleep(.03)
    raise AssertionError("unknown activation state, inspect live worker")


def expected(node, revision, cache="HIT"):
    return Result(200, node, revision, revision, cache, PRICES[revision])


def public_pair(edge, versions):
    replies = [fetch(edge), fetch(edge, "17")]
    require({r.node: r for r in replies} == {k: expected(k, v) for k, v in versions.items()}, replies)
    return replies


def preflight(nodes, revision):
    # A warm HIT alone may conceal an unreadable release at the origin.
    direct = {node: fetch(p, revision) for node, p in nodes.items()}
    if any(reply != expected(node, revision, "BYPASS") for node, reply in direct.items()):
        return False, direct
    for node, p in nodes.items():
        fill = fetch(p, revision, probe=False)
        require(fill in (expected(node, revision, "MISS"), expected(node, revision)), fill)
        hit = fetch(p, revision, probe=False)
        require(hit == expected(node, revision), hit)
    return True, direct


def publish(master, root, edge, nodes, revision):
    ok, checks = preflight(nodes, revision)
    if ok:
        switch(master, root, edge, nodes["A"], ingress(nodes, revision), revision)
    return ok, checks


def origin_handler(missing, wrong, calls):
    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            node = self.headers.get("X-Lab-Node")
            rev = self.headers.get("X-Catalog-Revision")
            if (self.path != ROUTE or node not in ("A", "B") or rev not in PRICES
                    or self.headers.get_all("X-Catalog-Revision") != [rev]):
                self.send_error(404)
                return
            failed = (node, rev) in missing
            calls[node, rev, 503 if failed else 200] += 1
            body = b"snapshot unavailable" if failed else PRICES[rev]
            if (node, rev) in wrong:
                body = BEFORE
            self.send_response(503 if failed else 200)
            if failed:
                self.send_header("Cache-Control", "no-store")
            else:
                self.send_header("X-Snapshot", rev)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    return Origin


def exercise(binary, independent):
    missing = set()
    wrong = set()
    calls = Counter()

    Origin = origin_handler(missing, wrong, calls)
    with (TemporaryDirectory(prefix="price-pool-") as tmp,
          ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin, ExitStack() as stack):
        home = Path(tmp)
        thread = Thread(target=origin.serve_forever)
        thread.start()
        stack.callback(thread.join, 3)
        stack.callback(origin.shutdown)
        nodes, masters = {}, {}
        for node in ("A", "B"):
            (home / node).mkdir()
            nodes[node] = port()
            masters[node] = stack.enter_context(nginx(
                binary, home / node, nodes[node], origin.server_port, "on",
                template=cache_config(node, "17" if independent else None)))
        edge = port()
        root = home / "entry"
        root.mkdir()
        master = stack.enter_context(nginx(binary, root, edge, origin.server_port, "off",
                                           template=ingress(nodes, "17")))
        first = [fetch(edge), fetch(edge)]
        require({r.node: r for r in first} == {n: expected(n, "17", "MISS") for n in nodes}, first)
        public_pair(edge, dict.fromkeys(nodes, "17"))
        require(all(calls[n, "17", 200] == 1 for n in nodes), calls)
        if independent:
            switch(masters["A"], home / "A", nodes["A"], origin.server_port, cache_config("A", "18"), "18")
            require(fetch(nodes["A"], "18", probe=False) == expected("A", "18", "MISS"), calls)
            replies = public_pair(edge, {"A": "18", "B": "17"})
            # Observe the regression in request order, even if the first HIT was from B.
            replies.extend(public_pair(edge, {"A": "18", "B": "17"}))
            require(any(a.body == AFTER and b.body == BEFORE for a, b in zip(replies, replies[1:])), replies)
            print("PASS independent rollout: A HIT 21900 -> B HIT 19900, both versioned")
        else:
            # B had a good cached copy before its source lost revision 18.
            require(fetch(nodes["B"], "18", probe=False) == expected("B", "18", "MISS"), calls)
            missing.add(("B", "18"))
            require(fetch(nodes["B"], "18", probe=False) == expected("B", "18"), calls)

            def entry_state():
                return ready(edge), (root / "nginx.conf").read_bytes()

            old = entry_state()
            ok, checks = publish(master, root, edge, nodes, "18")
            require(not ok and checks["A"] == expected("A", "18", "BYPASS"), checks)
            require(checks["B"] == Result(503, "B", "18", None, "BYPASS", b"snapshot unavailable"), checks)
            require(entry_state() == old and old[0][0] == "17", "failed candidate became active")
            public_pair(edge, dict.fromkeys(nodes, "17"))
            print("PASS candidate 18: B HIT 21900 but BYPASS 503; entry kept 17, A/B HIT 19900")
            missing.clear()
            wrong.add(("B", "18"))
            ok, checks = publish(master, root, edge, nodes, "18")
            require(not ok and checks["B"] == Result(200, "B", "18", "18", "BYPASS", BEFORE), checks)
            require(entry_state() == old, "incorrect price was published")
            require(fetch(nodes["B"], "18", probe=False) == expected("B", "18"), "probe replaced warm copy")
            public_pair(edge, dict.fromkeys(nodes, "17"))
            print("PASS candidate 18: B BYPASS 200 tagged 18 but 19900; entry kept 17, B still HIT 21900 on 18")
            wrong.clear()
            for rev, price in [("18", 21900), ("19", 19900)]:
                ok, checks = publish(master, root, edge, nodes, rev)
                require(ok, checks)
                before = calls.copy()
                public_pair(edge, dict.fromkeys(nodes, rev))
                public_pair(edge, dict.fromkeys(nodes, rev))
                require(before == calls, calls)
                print(f"PASS entry {rev}: A/B HIT {price}, forged headers ignored, 4 reads, 0 new fills")
            require(calls == Counter({("A", "17", 200): 1, ("B", "17", 200): 1,
                                      ("A", "18", 200): 4, ("B", "18", 200): 3, ("B", "18", 503): 1,
                                      ("A", "19", 200): 2, ("B", "19", 200): 2}), calls)
            print("PASS origin: 17=2, 18=7+one 503, rollback 19=4; fresh keys on both gateways")
    require(not thread.is_alive() and not home.exists(), "temporary servers or cache left over")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    exercise(binary, independent=True)
    exercise(binary, independent=False)
