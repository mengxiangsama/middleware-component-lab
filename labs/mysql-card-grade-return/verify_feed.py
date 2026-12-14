"""Loopback HTTP -> Go Fetch -> PyMySQL transaction -> existing ranking.sql."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal as D
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import signal
import subprocess
import sys
from threading import Barrier, Thread

import pymysql
from feed_import import SOURCE, Conflict, apply_page
from verify import interrupt, main

LAB = Path(__file__).resolve().parent
# The fixture supplies stable IDs and verified grades separately from market JSON.
CATALOG = {"01": (101, 7, "PSA:9"), "1": (102, 7, "PSA:10"),
           "02": (201, 7, "PSA:9"), "2": (202, 7, "PSA:10"), "ad": (301, 7, "PSA:9"),
           "collision": (10, 7, "PSA:9")}  # Deliberate clash with fixture.sql.


def fetch(binary, items, *, reject=None):
    body = json.dumps({"Items": items}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, args=(0.01,))
        thread.start()
        try:
            proc = subprocess.run([str(binary), str(http.server_port)], capture_output=True, timeout=6)
        finally:
            http.shutdown()
            thread.join()
    if reject:
        assert proc.returncode == 1 and not proc.stdout and reject in proc.stderr
        return
    proc.check_returncode()
    return json.loads(proc.stdout)


def exercise(cfg, binary):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION(),@@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE card_feed_fixture")
        cur.execute("USE card_feed_fixture")
        for filename in ("fixture.sql", "feed_schema.sql"):
            for statement in (LAB / filename).read_text().split(";"):
                if statement.strip():
                    cur.execute(statement)
        cur.execute("INSERT INTO feed_progress VALUES (%s,0,NULL)", (SOURCE,))

    cfg = dict(cfg, database="card_feed_fixture")
    ranking = (LAB / "ranking.sql").read_text()

    def inspect():
        with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
            cur.execute("SELECT last_page,page_hash FROM feed_progress")
            progress = cur.fetchone()
            cur.execute("SELECT event_id,canonical_fact FROM feed_event ORDER BY event_id")
            receipts = cur.fetchall()
            cur.execute("SELECT sale_id,price FROM card_sale WHERE market_key='LAB' ORDER BY sale_id")
            sales = cur.fetchall()
            cur.execute(ranking, dict(start="2026-12-02", end="2026-12-03", market="LAB",
                                      currency="CNY", mid_min=500, high_min=1000, band=None))
            return progress, receipts, sales, cur.fetchall()

    def write(number, rows, barrier=None):
        with closing(pymysql.connect(**cfg)) as conn:
            if barrier is not None:
                barrier.wait(timeout=5)
            return apply_page(conn, number, rows, CATALOG)

    def refuse(number, rows, reason):
        before = inspect()
        try:
            write(number, rows)
        except Conflict as exc:
            assert str(exc) == reason, exc
        else:
            raise AssertionError("unexpected commit")
        assert inspect() == before

    prior = "2026-12-02 07:59:59.999"
    current = "2026-12-02 08:00:00"
    a = dict(ID="01", Price="499.9999", Status=100, EffectiveDate=prior)
    b = dict(ID="1", Price="900", Status=100, EffectiveDate=prior)
    ad = dict(ID="ad", Price="1", Status=200)
    latest = [dict(ID="02", Price="500", Status=100, EffectiveDate=current),
              dict(ID="2", Price="1000", Status=100, EffectiveDate=current)]
    first = fetch(binary, [a, b, ad])
    assert write(1, first) == "APPLIED"
    progress, receipts, sales, board = inspect()
    assert progress[0] == 1 and [row[0] for row in receipts] == [b"01", b"1", b"ad"]
    assert sales == ((101, D("499.9999")), (102, D("900"))) and not board
    print("PASS page 1: 01 and 1 distinct, 3 receipts, 2 sales, no listing on board")

    # Insert both good sales before the last ID collides. No partial page may survive.
    for changed in [dict(a, Price="499.9998"), dict(a, Status=200),
                    dict(a, EffectiveDate=current), dict(ad, Status=100, EffectiveDate=current)]:
        refuse(2, fetch(binary, latest + [changed]), "changed event")
    refuse(3, fetch(binary, latest), "stale or skipped page")
    for bad, reason in [(dict(a, Price="10000000000"), b"not representable"),
                        (dict(a, EffectiveDate=prior + "9"), b"not representable"),
                        (dict(a, Status=-2), b"unresolved event"),
                        (latest[0], b"duplicated ID")]:
        fetch(binary, latest + [bad], reject=reason)
    assert inspect() == (progress, receipts, sales, board)
    print("PASS 4 late conflicts rolled back, skipped page blocked, 4 invalid inputs rejected; cursor=1")

    # A duplicate internal sale_id can be an unrelated trade, not an idempotent retry.
    refuse(2, fetch(binary, latest + [dict(a, ID="unknown")]), "unmapped event")
    try:
        write(2, fetch(binary, latest + [dict(a, ID="collision")]))
    except pymysql.err.IntegrityError as exc:
        assert exc.args[0] == 1062
    else:
        raise AssertionError("duplicate sale ID was swallowed")
    assert inspect() == (progress, receipts, sales, board)
    print("PASS unmapped event rejected; unrelated duplicate key 1062 rolled back the whole page")

    # Overlap an earlier sale and listing. Two connections try the same corrected page.
    second = fetch(binary, latest + [dict(b, Price="900.0000"), ad])
    barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(write, 2, second, barrier) for _ in range(2)]
        assert sorted(f.result() for f in attempts) == ["APPLIED", "REPLAY"]
    after = inspect()
    progress, receipts, sales, board = after
    assert progress[0] == 2 and len(receipts) == 5 and len(sales) == 4
    assert board == (
        (7, "PSA:10", 202, "sale-202", 102, D("900"), D("1000"), D("11.11"), "HIGH"),
        (7, "PSA:9", 201, "sale-201", 101, D("499.9999"), D("500"), D("0.00"), "MID"),
    ), board
    assert write(2, fetch(binary, latest + [b, ad])) == "REPLAY"
    assert inspect() == after
    refuse(2, fetch(binary, latest), "changed page")
    refuse(1, first, "stale or skipped page")
    print("PASS concurrent page 2: APPLIED + REPLAY, retry unchanged, 5 receipts, 4 sales, cursor=2")
    print("PASS PSA:9 499.9999 -> 500 MID +0.00%, PSA:10 900 -> 1000 HIGH +11.11%")

    # A saved receipt alone must not turn a damaged report row into a successful retry.
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("UPDATE card_sale SET price=1 WHERE sale_id=201")
        refuse(2, second, "stored sale differs")
        cur.execute("UPDATE card_sale SET price=500 WHERE sale_id=201")
    assert write(2, second) == "REPLAY" and inspect() == after
    print("PASS damaged sale blocked replay, verified fixture repair restored the same board")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions for the grade feed lab")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    server, base, library, binary = (Path(arg).resolve() for arg in sys.argv[1:])
    main(server, base, library, exercise=lambda cfg, _: exercise(cfg, binary))
