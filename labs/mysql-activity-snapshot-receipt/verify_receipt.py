"""Synthetic activity selection; real MySQL transaction and loopback HTTP."""
import http.client
import json
import signal
import socket
import sys
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from threading import Thread

import pymysql
from verify import interrupt, main
from verify_waits import exercise_waits

TTL = 300


def database_time(cur):
    # A separate statement begins after the locking read has actually returned.
    cur.execute("SELECT UNIX_TIMESTAMP()")
    return cur.fetchone()[0]


def first_page(conn, viewer, key, category, size, *, clock=database_time, before_receipt=None):
    # The example accepts a single visible ASCII key and an already normalized category.
    if (not isinstance(key, bytes) or not 1 <= len(key) <= 64 or any(b < 33 or b > 126 for b in key)
            or not isinstance(category, str) or not category.isascii() or not 1 <= len(category) <= 16
            or type(size) is not int or not 1 <= size <= 100):
        return 400, {"error": "invalid_key_or_query"}
    identity = (viewer, key)
    fingerprint = (category.encode("ascii"), size)
    conn.begin()
    try:
        with conn.cursor() as cur:
            # The no-op upsert serializes identical requests, including a new key.
            cur.execute("INSERT INTO snapshot_receipt VALUES (%s,%s,%s,%s,NULL) "
                        "ON DUPLICATE KEY UPDATE version=version", (*identity, *fingerprint))
            cur.execute("SELECT category,page_size,version FROM snapshot_receipt "
                        "WHERE viewer=%s AND request_key=%s FOR UPDATE", identity)
            old_category, old_size, version = cur.fetchone()
            if (old_category, old_size) != fingerprint:
                conn.rollback()
                return 409, {"error": "key_used_for_different_query"}
            if version is not None:
                cur.execute("SELECT expires_at,ordered_ids FROM activity_snapshot "
                            "WHERE version=%s FOR SHARE", (version,))
                row = cur.fetchone()
                expired = row is None or clock(cur) >= row[0]
                conn.commit()
                if expired:
                    return 410, {"error": "refresh_with_new_key"}
                original = json.loads(row[1])
                return 200, page(version, original, size)

            cur.execute("SELECT id FROM candidate WHERE category=%s AND visible=1 "
                        "ORDER BY id LIMIT 201", (category,))
            ordered = [row[0] for row in cur.fetchall()]
            if len(ordered) > 200:
                conn.rollback()
                return 422, {"error": "too_many_candidates"}
            cur.execute("INSERT INTO activity_snapshot (expires_at,ordered_ids) VALUES (%s,%s)",
                        (clock(cur) + TTL, json.dumps(ordered)))
            version = cur.lastrowid
            if before_receipt:
                before_receipt()
            cur.execute("UPDATE snapshot_receipt SET version=%s "
                        "WHERE viewer=%s AND request_key=%s AND version IS NULL",
                        (version, *identity))
            if cur.rowcount != 1:
                raise RuntimeError("missing receipt placeholder")
        conn.commit()
        return 201, page(version, ordered, size)
    except pymysql.err.OperationalError as failure:
        conn.rollback()
        if failure.args[0] == 1205:
            return 503, {"error": "lock_timeout"}
        raise
    except BaseException:
        conn.rollback()
        raise


def page(version, ordered, size):
    return {"version": version, "total": len(ordered), "ids": ordered[:size]}


@contextmanager
def serve(cfg, dispatch):
    """Loopback fixture with one InnoDB connection per request."""
    disconnected = Queue()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            assert self.path == "/activity-snapshots"
            # Credentials and dropped response are controlled by this test.
            viewer = {"fixture-A": 10, "fixture-B": 11}[self.headers["Authorization"]]
            keys = self.headers.get_all("Idempotency-Key", [])
            key = keys[0].encode("latin-1") if len(keys) == 1 else b""
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with closing(pymysql.connect(**cfg, database="activity_receipt_lab")) as conn:
                status, result = dispatch(conn, viewer, key, body["category"], body["size"])
            if self.headers.get("X-Test-Drop") == "yes":
                assert status == 201
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                disconnected.put((key, status))
                return
            payload = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as web:
        web.daemon_threads = False
        thread = Thread(target=web.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()

        def post(key="first", category="promo", size=1, viewer="fixture-A", drop=False):
            keys = {} if key is None else {"Idempotency-Key": key}
            with closing(http.client.HTTPConnection(*web.server_address, timeout=12)) as client:
                client.request("POST", "/activity-snapshots", json.dumps(
                    {"category": category, "size": size}), {
                    "Authorization": viewer, **keys,
                    "X-Test-Drop": "yes" if drop else "no",
                    "Content-Type": "application/json",
                })
                try:
                    response = client.getresponse()
                except http.client.RemoteDisconnected:
                    if drop:
                        # Also require confirmation from the handler, not just a closed socket.
                        assert disconnected.get(timeout=3) == (key.encode("ascii"), 201)
                    raise
                return response.status, json.loads(response.read())

        try:
            yield post
        finally:
            web.shutdown()
            thread.join(6)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as cur:
        def db(sql, args=None):
            cur.execute(sql, args)
            return cur.fetchall()

        print("MySQL", db("SELECT VERSION()")[0][0])
        db("CREATE DATABASE activity_receipt_lab")
        db("USE activity_receipt_lab")
        for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if stmt.strip():
                db(stmt)
        db("INSERT INTO candidate VALUES (101,'promo',1),(102,'promo',1),(106,'promo',1),"
           "(104,'promo',0),(201,'new',1)")

        def fail():
            raise ValueError("forced failure after snapshot insert")

        try:
            first_page(admin, 10, b"rollback", "promo", 1, clock=lambda _: 1000, before_receipt=fail)
        except ValueError as err:
            assert str(err) == "forced failure after snapshot insert"
        else:
            raise AssertionError("injected failure must roll back")
        assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
        assert db("SELECT count(*) FROM snapshot_receipt") == ((0,),)
        print("Rollback leaves neither snapshot nor request receipt")

        tick = 1000

        def fixed_time(conn, viewer, token, category, size):
            return first_page(conn, viewer, token, category, size, clock=lambda _: tick)

        with serve(cfg, fixed_time) as post:
            for bad in (None, "", "k" * 65):
                assert post(key=bad)[0] == 400
            for bad in (0, True, 101):
                assert post(size=bad)[0] == 400
            assert db("SELECT COUNT(*) FROM snapshot_receipt") == ((0,),)
            assert db("SELECT COUNT(*) FROM activity_snapshot") == ((0,),)
            try:
                post(drop=True)
            except http.client.RemoteDisconnected:
                pass
            else:
                raise AssertionError("caller must not receive the committed version")
            [(original,)] = db("SELECT version FROM snapshot_receipt WHERE viewer=10 AND request_key='first'")
            assert json.loads(db("SELECT ordered_ids FROM activity_snapshot WHERE version=%s",
                                 (original,))[0][0]) == [101,102,106]
            db("UPDATE candidate SET visible=(id=104) WHERE category='promo'")
            assert post() == (200, {"version":original,"total":3,"ids":[101]})
            assert post(category="new")[0] == 409
            assert post(size=2)[0] == 409
            assert db("SELECT count(*) FROM activity_snapshot") == ((1,),)
            code, refresh = post(key="refresh")
            assert code == 201 and refresh["version"] != original
            assert (refresh["total"],refresh["ids"]) == (1,[104])
            code, other = post(viewer="fixture-B")
            assert code == 201 and other["version"] not in (original, refresh["version"])
            assert other["ids"] == [104]
            print("Lost HTTP reply: original [101,102,106] and total 3 retained; refresh [104]; changed query 409; viewers isolated")

            tick = 1299
            assert post()[0] == 200
            tick = 1300
            assert post()[0] == 410
            db("DELETE FROM activity_snapshot WHERE expires_at <= 1300")
            assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
            assert post()[0] == 410
            assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
            assert db("SELECT count(*) FROM snapshot_receipt") == ((3,),)
            code, newer = post(key="refresh-after-expiry")
            assert code == 201 and newer["ids"] == [104]
            print("Expiry boundary and data purge: old key still returns 410, explicit refresh creates one new snapshot")

            created, empty = post(key="empty", category="season")
            assert created == 201 and empty["ids"] == [] and empty["total"] == 0
            db("INSERT INTO candidate VALUES (301,'season',1)")
            assert post(key="empty", category="season") == (200, empty)
            code, fresh = post(key="season-refresh", category="season")
            assert code == 201 and fresh["ids"] == [301] and fresh["version"] != empty["version"]
            print("PASS empty snapshot replay total=0, explicit refresh ids=[301]")

        exercise_waits(cfg, db, serve, first_page)
        report = db(Path(__file__).with_name("check.sql").read_text())
        assert report == (
            ("dropped", 1, 1, 3, 101), ("empty", 1, 1, 0, None),
            ("first", 1, 0, None, None), ("resized", 1, 1, 3, 101),
            ("rolled-back", 1, 1, 1, 104), ("same", 1, 1, 3, 101),
            ("timeout", 1, 1, 3, 101),
        ), report
        print("PASS SQL: 7 selected receipts, empty list distinguished from purged snapshot")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
