"""Check cold fills against an independent public price after a successful rollout."""
import argparse
from collections import Counter
from contextlib import ExitStack
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import MappingProxyType

from verify import nginx, port, require
from verify_pool import (Result, cache_config, expected, fetch, ingress, origin_handler,
                         preflight, public_pair)
from verify_shared import serve
from verify_timeout import BEFORE


# Approved offline, never learned from the response under test. One public variant.
APPROVED = MappingProxyType({
    ("/public/catalog/SKU-100", "18"): b'{"sku":"SKU-100","public_price_cents":21900}',
})
UNAVAILABLE = b"price unavailable"


def validated_read(source, path, node, revision, approved):
    conn = HTTPConnection("127.0.0.1", source, timeout=2)
    try:
        conn.request("GET", path, headers={"X-Catalog-Revision": revision, "X-Lab-Node": node})
        with conn.getresponse() as res:
            if res.status == 503:
                return 503, UNAVAILABLE
            # Narrow fixture contract. Reject extra headers, including Set-Cookie,
            # Cache-Control, Vary, encodings and alternate framing, before reading.
            allowed = {"date", "server", "x-snapshot", "content-length"}
            if (res.status != 200 or any(k.lower() not in allowed for k in res.headers)
                    or res.headers.get_all("X-Snapshot") != [revision]
                    or res.headers.get_all("Content-Length") != [str(len(approved))]):
                return 502, UNAVAILABLE
            body = res.read()
            if body != approved:
                return 502, UNAVAILABLE
            return 200, body
    except (HTTPException, OSError):
        return 502, UNAVAILABLE
    finally:
        conn.close()


def guard_handler(source):
    class Guard(BaseHTTPRequestHandler):
        def do_GET(self):
            revision = self.headers.get("X-Catalog-Revision")
            node = self.headers.get("X-Lab-Node")
            approved = APPROVED.get((self.path, revision))
            if (approved is None or node not in ("A", "B")
                    or self.headers.get_all("X-Lab-Node") != [node]
                    or self.headers.get_all("X-Catalog-Revision") != [revision]):
                status, body = 502, UNAVAILABLE
            else:
                status, body = validated_read(source, self.path, node, revision, approved)
            self.send_response(status)
            if status == 200:
                self.send_header("X-Snapshot", revision)
                self.send_header("Content-Type", "application/json")
            else:
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    return Guard


def exercise(binary, guarded):
    missing, wrong, calls = set(), set(), Counter()

    class Source(origin_handler(missing, wrong, calls)):
        extra = None

        def send_header(self, keyword, value):
            super().send_header(keyword, value)
            if self.extra and keyword == "X-Snapshot":
                super().send_header(*self.extra)

    with TemporaryDirectory(prefix="price-refill-") as tmp, ExitStack() as stack:
        upstream = serve(stack, Source).server_port
        if guarded:
            upstream = serve(stack, guard_handler(upstream)).server_port

        def cache(node, directory, listen):
            root = Path(tmp) / directory
            root.mkdir()
            return nginx(binary, root, listen, upstream, "on", template=cache_config(node))

        nodes = {"A": port()}
        stack.enter_context(cache("A", "a", nodes["A"]))
        nodes["B"] = port()
        with cache("B", "b", nodes["B"]):
            ready, checks = preflight(nodes, "18")
            require(ready, checks)
            edge = port()
            stack.enter_context(nginx(binary, Path(tmp), edge, upstream, "off",
                                      template=ingress(nodes, "18")))
            public_pair(edge, dict.fromkeys(nodes, "18"))
            require(calls == Counter({("A", "18", 200): 2, ("B", "18", 200): 2}), calls)

        # Replace B with an empty disk on the same port. A and the edge stay up.
        wrong.add(("B", "18"))
        stack.enter_context(cache("B", "replacement", nodes["B"]))
        baseline = calls.copy()

        def pair(want, reads, outages=0):
            replies = [fetch(edge), fetch(edge, "17")]
            require({x.node: x for x in replies} == {"A": expected("A", "18"), "B": want}, replies)
            require(calls == baseline + Counter({("B", "18", 200): reads,
                                                 ("B", "18", 503): outages}), calls)

        if not guarded:
            pair(Result(200, "B", "18", "18", "MISS", BEFORE), 1)
            wrong.clear()
            pair(Result(200, "B", "18", "18", "HIT", BEFORE), 1)
            print("Direct: preflight OK, A HIT 21900, B 18/18 MISS 19900, repaired origin still HIT 19900")
            return

        rejected = Result(502, "B", "18", None, "MISS", UNAVAILABLE)
        pair(rejected, 1)
        pair(rejected, 2)
        wrong.clear()
        Source.extra = ("X-Snapshot", "17")
        pair(rejected, 3)
        Source.extra = ("Cache-Control", "private")
        pair(rejected, 4)
        Source.extra = None
        missing.add(("B", "18"))
        pair(rejected._replace(status=503), 4, 1)
        print("Checked: A HIT 21900, cold B wrong price twice 502, duplicate snapshot 502, private 502, missing 503")
        missing.clear()
        pair(expected("B", "18", "MISS"), 5, 1)
        pair(expected("B", "18"), 5, 1)
        unknown = fetch(nodes["B"], "17", probe=False)
        require(unknown == Result(502, "B", "17", None, "MISS", UNAVAILABLE), unknown)
        pair(expected("B", "18"), 5, 1)
        print("Repaired B: same key MISS 21900 then HIT 21900, unapproved 17 rejected before origin")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    executable = shutil.which(parser.parse_args().nginx)
    if not executable:
        parser.error("NGINX executable not found")
    subprocess.run([executable, "-v"], check=True, timeout=3)
    exercise(executable, guarded=False)
    exercise(executable, guarded=True)
