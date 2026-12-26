"""Join the Go grade-page output to independently verified, event-keyed card tags."""
from collections.abc import Mapping
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import subprocess
import sys
from threading import Thread

from verify import CATALOG, FAMILY, TITLE, ListingIdentity, build_catalog, check, resolve


def stage_sales(rows, verified, catalog):
    """One fixed source and revision. Return (issues, facts), never a partial sale page."""
    issues, facts = [], []
    for row in rows:
        event = row["ID"]
        if row["Disposition"] == "LISTING":
            continue
        if row["Disposition"] != "SALE" or event not in verified:
            issues.append((event, "unverified"))
            continue
        family, title, variant, grading = verified[event]
        status, key = resolve(family, title, variant, grading, catalog=catalog)
        if status != "linked":
            issues.append((event, status))
            continue
        facts.append((event, key, grading, row["Price"]["Units4"], row["SaleUTC"]))
    return (issues, []) if issues else ([], facts)


def stage_tag_rows(rows, tag_rows, catalog, *, require_final_number=False):
    """Accept a page-local sequence before any event-keyed dict can discard conflicts."""
    if type(require_final_number) is not bool:
        raise ValueError("expected boolean title policy")
    if isinstance(tag_rows, Mapping):
        raise ValueError("original tag rows required")
    rows = tuple(rows)
    sales = {r["ID"] for r in rows if r["Disposition"] == "SALE"}
    if len({r["ID"] for r in rows}) != len(rows):
        raise ValueError("duplicate page event")
    verified = {}
    for event, family, title, variant, grading in tag_rows:
        if not isinstance(event, str) or event not in sales:
            raise ValueError("tag outside page sales")
        value = (family, title, variant, grading)
        if event in verified and verified[event] != value:
            return [(event, "tag_conflict")], []
        verified[event] = value
    if require_final_number:
        # Only for feeds that guarantee a final, whitespace-separated card number.
        # Compare before fuzzy normalization so leading zeros remain significant.
        for event, (family, title, _, _) in verified.items():
            parts = title.rsplit(None, 1) if isinstance(title, str) else []
            if (not isinstance(family, ListingIdentity) or len(parts) != 2
                    or parts[-1] != family.number):
                return [(event, "title_number_mismatch")], []
    return stage_sales(rows, verified, catalog)


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/page":
            self.send_error(404)
            return
        body = json.dumps({"Items": self.server.items}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def fetch(binary, items, *, invalid=False):
    with HTTPServer(("127.0.0.1", 0), Page) as server:
        server.items = items
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            child = subprocess.run([binary, str(server.server_port)], capture_output=True,
                                   text=True, timeout=7)
        finally:
            server.shutdown()
            thread.join()
    if invalid:
        check((child.returncode, child.stdout), (1, ""))
        if "unresolved event" not in child.stderr:
            raise AssertionError(child.stderr)
        return
    check(child.returncode, 0)
    return json.loads(child.stdout)


def verify_page(binary):
    stamp = "2026-12-12 00:00:00"
    items = [
        dict(ID="007", Price="1.2345", EffectiveDate=stamp, Status=100),
        dict(ID="offer", Price="99.99", EffectiveDate=stamp, Status=200),
        dict(ID="7", Price="9.8765", EffectiveDate=stamp, Status=100),
    ]
    # Trusted side input is deliberately in the opposite order, not inferred from JSON titles.
    tags = {"7": (FAMILY, TITLE, "image", "PSA10"), "007": (FAMILY, TITLE, "image", "raw")}
    rows = fetch(binary, items)
    check([r["Disposition"] for r in rows], ["SALE", "LISTING", "SALE"])
    alias = replace(CATALOG["card-image-psa10"], title="旧版图鉴 异图 金标")
    ambiguous = build_catalog([*CATALOG.items(), ("legacy", alias)])
    check(stage_sales(rows, tags, ambiguous), ([("7", "review")], []))
    check(stage_sales(rows, {"007": tags["007"]}, CATALOG), ([("7", "unverified")], []))
    print("page sales=2 listing=1 conflict=7 staged=0 missing_tags_staged=0")
    utc = "2026-12-11T16:00:00Z"
    expected = [("007", "card-image-raw", "raw", 12345, utc),
                ("7", "card-image-psa10", "PSA10", 98765, utc)]
    check(stage_sales(rows, tags, CATALOG), ([], expected))
    replay = fetch(binary, items)
    check(stage_sales(replay, tags, CATALOG), ([], expected))
    check(stage_sales(replay, tags, ambiguous), ([("7", "review")], []))
    fetch(binary, [*items, dict(ID="unknown", Price="1.00", Status=-2)], invalid=True)
    print("corrected 007=raw:12345 7=PSA10:98765 replay=same unknown_status=no_page")


if __name__ == "__main__":
    verify_page(sys.argv[1])
