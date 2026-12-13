"""Disposable MySQL/HTTP proof: queued or published exports do not outlive a grant."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
import signal
import sys
import time

import pymysql
from verify import interrupt, main

# Demo identities only. Bind real identities in trusted authentication middleware.
TOKENS = {"fixture-north": (1, 7), "fixture-south": (2, 7), "fixture-other": (1, 8)}
LOCK = """SELECT edition,active FROM shop_grant
          WHERE tenant_id=%s AND actor_id=%s AND shop_id=%s FOR UPDATE"""
SCOPED = """FROM export_job j JOIN shop_grant g
              ON g.tenant_id=j.tenant_id AND g.actor_id=j.actor_id AND g.shop_id=j.shop_id
             AND g.edition=j.edition AND g.active=1"""
BY_ACTOR = "WHERE j.tenant_id=%s AND j.actor_id=%s AND j.job_id=%s"
HEADER = b"shipment_id\n"


@contextmanager
def session(cfg, *, transaction=False):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        if transaction:
            db.begin()
        try:
            yield cur
            if transaction:
                db.commit()
        except BaseException:
            if transaction:
                db.rollback()
            raise


def job(cfg, actor, shop, job_id):
    with session(cfg, transaction=True) as cur:
        cur.execute(LOCK, (*actor, shop))
        grant = cur.fetchone()
        if grant is None or not grant[1]:
            return False
        cur.execute("""INSERT INTO export_job (tenant_id,actor_id,job_id,shop_id,edition)
                       VALUES (%s,%s,%s,%s,%s)""", (*actor, job_id, shop, grant[0]))
        return True


def prepare(cfg, key):
    # LEFT JOIN preserves an authorized request with zero source rows.
    with session(cfg) as cur:
        cur.execute(f"""SELECT j.shop_id,j.edition,s.shipment_id {SCOPED}
                        LEFT JOIN export_source s ON s.tenant_id=j.tenant_id AND s.shop_id=j.shop_id
                        {BY_ACTOR} ORDER BY s.shipment_id""", key)
        rows = cur.fetchall()
    if not rows:
        return None
    shop, edition, _ = rows[0]
    payload = HEADER + b"".join(f"{n}\n".encode("ascii") for _, _, n in rows if n is not None)
    return shop, edition, payload


def publish(cfg, key, staged):
    shop, edition, payload = staged
    with session(cfg, transaction=True) as cur:
        cur.execute(LOCK, (*key[:2], shop))
        if cur.fetchone() != (edition, 1):
            return "STALE_GRANT"
        cur.execute("""UPDATE export_job SET payload=%s
                       WHERE tenant_id=%s AND actor_id=%s AND job_id=%s
                         AND shop_id=%s AND edition=%s AND payload IS NULL""",
                    (payload, *key, shop, edition))
        return "READY" if cur.rowcount else "NO_CHANGE"


def revoke_or_regrant(cur, actor, shop, active):
    cur.execute("""UPDATE shop_grant SET edition=edition+1,active=%s
                   WHERE tenant_id=%s AND actor_id=%s AND shop_id=%s AND active<>%s""",
                (active, *actor, shop, active))
    assert cur.rowcount == 1


def observed_grant_wait(cfg):
    with session(cfg) as cur:
        end = time.monotonic() + 4
        while time.monotonic() < end:
            cur.execute("""SELECT COUNT(*) FROM performance_schema.data_lock_waits w
                            JOIN performance_schema.data_locks r
                              ON r.ENGINE=w.ENGINE AND r.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                           WHERE r.OBJECT_SCHEMA=DATABASE() AND r.OBJECT_NAME='shop_grant'
                             AND r.INDEX_NAME='PRIMARY' AND r.LOCK_TYPE='RECORD'""")
            if cur.fetchone()[0]:
                return
            time.sleep(0.025)
    raise AssertionError("No observed grant record lock wait")


def handler(cfg):
    class Download(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def do_GET(self):
            actor = TOKENS.get(self.headers.get("Authorization", ""))
            route = re.fullmatch(r"/exports/([1-9][0-9]{0,8})", self.path)
            row = None
            if actor is not None and route is not None:
                # One primary-DB read; no reuse of a prior request or long-lived snapshot.
                with session(cfg) as cur:
                    cur.execute(f"SELECT j.payload {SCOPED} {BY_ACTOR} AND j.payload IS NOT NULL",
                                (*actor, int(route[1])))
                    row = cur.fetchone()
            data = row[0] if row else b""
            self.send_response(200 if row else 404)
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Content-Length", str(len(data)))
            if row:
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="shipments.csv"')
            self.end_headers()
            self.wfile.write(data)
    return Download


def get(server, token, job_id):
    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as http:
        http.request("GET", f"/exports/{job_id}", headers={"Authorization": token})
        with http.getresponse() as r:
            assert r.getheader("Cache-Control") == "private, no-store"
            result = r.status, r.read()
            assert bool(r.getheader("Content-Disposition")) == (r.status == 200)
            return result


def run(config, _data):
    with session(config) as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE export_grant_lab")
    cfg = dict(config, database="export_grant_lab")
    north, south = TOKENS["fixture-north"], TOKENS["fixture-south"]
    with session(cfg) as cur:
        for ddl in Path(__file__).with_name("export-grant.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
        cur.executemany("INSERT INTO shop_grant VALUES (%s,%s,%s,1,1)",
                        [(1, 7, 4), (1, 7, 8), (2, 7, 4)])
        cur.executemany("INSERT INTO export_source VALUES (%s,%s,%s)",
                        [(1, 4, 101), (1, 4, 105), (1, 5, 503), (2, 4, 204)])
    assert not job(cfg, north, 5, 91)
    assert job(cfg, north, 4, 11) and job(cfg, north, 4, 12)
    assert job(cfg, south, 4, 11) and job(cfg, north, 8, 13)
    staged = prepare(cfg, (*north, 12))
    first = prepare(cfg, (*north, 11))
    assert first == staged == (4, 1, HEADER + b"101\n105\n")
    assert publish(cfg, (*north, 11), first) == "READY"
    assert publish(cfg, (*north, 11), first) == "NO_CHANGE"
    for key in ((*south, 11), (*north, 13)):
        assert publish(cfg, key, prepare(cfg, key)) == "READY"

    with HTTPServer(("127.0.0.1", 0), handler(cfg)) as server, ThreadPoolExecutor(max_workers=2) as threads:
        running = threads.submit(server.serve_forever, 0.05)
        try:
            assert get(server, "fixture-north", 11) == (200, HEADER + b"101\n105\n")
            assert get(server, "fixture-south", 11) == (200, HEADER + b"204\n")
            assert get(server, "fixture-other", 11) == (404, b"")
            assert get(server, "fixture-north", 12) == (404, b"")
            assert get(server, "fixture-north", 13) == (200, HEADER)
            print("authorized north: 101,105; same IDs in another tenant: 204; other actor: no bytes; empty export: header only")

            with session(cfg, transaction=True) as revoker:
                revoke_or_regrant(revoker, north, 4, False)
                pending = threads.submit(publish, cfg, (*north, 12), staged)
                observed_grant_wait(cfg)
                # Still uncommitted: an independent lookup sees the last committed grant.
                assert get(server, "fixture-north", 11) == (200, HEADER + b"101\n105\n")
            assert pending.result(timeout=8) == "STALE_GRANT"
            assert prepare(cfg, (*north, 12)) is None
            assert not job(cfg, north, 4, 14)
            with session(cfg) as cur:
                cur.execute("""SELECT job_id,OCTET_LENGTH(payload) FROM export_job
                               WHERE tenant_id=1 AND actor_id=7 AND shop_id=4 ORDER BY job_id""")
                assert cur.fetchall() == ((11, len(first[2])), (12, None))
            assert get(server, "fixture-north", 11) == (404, b"")
            assert get(server, "fixture-north", 12) == (404, b"")
            assert get(server, "fixture-south", 11) == (200, HEADER + b"204\n")
            print("observed primary grant lock wait; revoked before publication: no blob; prior blob retained but HTTP returned no bytes")

            with session(cfg, transaction=True) as admin:
                revoke_or_regrant(admin, north, 4, True)
            assert get(server, "fixture-north", 11) == (404, b"")
            assert publish(cfg, (*north, 12), staged) == "STALE_GRANT"
            assert job(cfg, north, 4, 14)
            fresh = prepare(cfg, (*north, 14))
            assert fresh == (4, 3, HEADER + b"101\n105\n")
            assert publish(cfg, (*north, 14), fresh) == "READY"
            assert get(server, "fixture-north", 14) == (200, fresh[2])
            print("regrant does not revive old output; newly created edition-3 job downloads")
        finally:
            server.shutdown()
            running.result(timeout=5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
