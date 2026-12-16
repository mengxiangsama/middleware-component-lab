"""Synthetic activity selection; real MySQL transaction and loopback HTTP."""
import http.client
import json
import signal
import socket
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pymysql
from verify import interrupt, main

TTL = 300


def first_page(conn, viewer, key, category, size, now, before_receipt=None):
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
                conn.commit()
                if row is None or now >= row[0]:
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
                        (now + TTL, json.dumps(ordered)))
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
    except BaseException:
        conn.rollback()
        raise


def page(version, ordered, size):
    return {"version": version, "total": len(ordered), "ids": ordered[:size]}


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
            first_page(admin, 10, b"rollback", "promo", 1, 1000, fail)
        except ValueError as err:
            assert str(err) == "forced failure after snapshot insert"
        else:
            raise AssertionError("injected failure must roll back")
        assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
        assert db("SELECT count(*) FROM snapshot_receipt") == ((0,),)
        print("Rollback leaves neither snapshot nor request receipt")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                assert self.path == "/activity-snapshots"
                # Credentials, clock and dropped response are controlled by this test.
                viewer = {"fixture-A": 10, "fixture-B": 11}[self.headers["Authorization"]]
                key = self.headers["Idempotency-Key"].encode("ascii")
                now = int(self.headers["X-Test-Time"])
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with closing(pymysql.connect(**cfg, database="activity_receipt_lab")) as conn:
                    status, result = first_page(conn, viewer, key, body["category"], body["size"], now)
                if self.headers.get("X-Test-Drop") == "yes":
                    assert status == 201
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                payload = json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as web:
            thread = Thread(target=web.serve_forever, daemon=True)
            thread.start()

            def post(key="first", category="promo", size=1, now=1000,
                     viewer="fixture-A", drop=False):
                with closing(http.client.HTTPConnection(*web.server_address, timeout=6)) as client:
                    client.request("POST", "/activity-snapshots", json.dumps(
                        {"category": category, "size": size}), {
                        "Authorization": viewer, "Idempotency-Key": key, "X-Test-Time": str(now),
                        "X-Test-Drop": "yes" if drop else "no",
                        "Content-Type": "application/json",
                    })
                    response = client.getresponse()
                    return response.status, json.loads(response.read())

            try:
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

                assert post(now=1299)[0] == 200
                assert post(now=1300)[0] == 410
                db("DELETE FROM activity_snapshot WHERE expires_at <= 1300")
                assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
                assert post(now=1300)[0] == 410
                assert db("SELECT count(*) FROM activity_snapshot") == ((0,),)
                assert db("SELECT count(*) FROM snapshot_receipt") == ((3,),)
                code, newer = post(key="refresh-after-expiry", now=1300)
                assert code == 201 and newer["ids"] == [104]
                print("Expiry boundary and data purge: old key still returns 410, explicit refresh creates one new snapshot")
            finally:
                web.shutdown()
                thread.join(6)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
