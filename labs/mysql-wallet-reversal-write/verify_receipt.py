"""Terminal results for interactive redemption, with a real lost HTTP reply fixture."""
from contextlib import closing
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import signal
import socket
import sys
from threading import Thread

import pymysql

from reverse import reverse, transaction
from verify import interrupt, main
from verify_write import LAB, read
from verify_shared_balance import balance, credits


def lookup(db, wallet, key):
    rows = read(db, "SELECT units,result FROM spend_receipt WHERE wallet_id=%s AND request_id=%s",
                (wallet, key))
    return rows[0] if rows else None


def apply(db, wallet, key, units):
    if not isinstance(key, bytes) or not 0 < len(key) <= 40 or type(units) is not int or units <= 0:
        raise ValueError("invalid spend request")
    with transaction(db), db.cursor() as cur:
        cur.execute("SELECT wallet_id FROM wallet WHERE wallet_id=%s FOR UPDATE", (wallet,))
        if cur.fetchone() is None:
            raise ValueError("unknown wallet")
        cur.execute("""SELECT units,result FROM spend_receipt
                       WHERE wallet_id=%s AND request_id=%s FOR UPDATE""", (wallet, key))
        previous = cur.fetchone()
        if previous:
            return previous[1] if previous[0] == units else "CONFLICT"
        cur.execute("""UPDATE wallet SET balance_units=balance_units-%s
                       WHERE wallet_id=%s AND balance_units >= %s""", (units, wallet, units))
        result = "SPENT" if cur.rowcount else "INSUFFICIENT"
        cur.execute("INSERT INTO spend_receipt VALUES (%s,%s,%s,%s)", (wallet, key, units, result))
        return result  # Context manager commits before returning to the handler.


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as obs:
        assert read(obs, "SELECT VERSION()") == (("8.0.46",),)
        assert read(obs, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        read(obs, "CREATE DATABASE receipt_fixture")
        read(obs, "USE receipt_fixture")
        for ddl in ("schema.sql", "spend-receipt.sql"):
            for sql in (LAB / ddl).read_text().split(";"):
                if sql.strip():
                    read(obs, sql)
        read(obs, "INSERT INTO wallet VALUES (1,1000),(2,77)")
        read(obs, "INSERT INTO redeem_debit VALUES (1,101,8000,1)")
        db_config = dict(cfg, database="receipt_fixture")

        class Handler(BaseHTTPRequestHandler):
            # Fixture only: wallet 1 fixed in server code, no real auth or external calls.
            def log_message(self, *_):
                pass

            def reply(self, status, record):
                payload = json.dumps(record).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):
                key = self.path.removeprefix("/attempts/").encode("ascii")
                with closing(pymysql.connect(**db_config)) as db:
                    result = lookup(db, 1, key)
                self.reply(200 if result else 404, result)

            def do_POST(self):
                key = self.path.removeprefix("/attempts/").encode("ascii")
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                cut = self.headers.get("Fixture-Cut")
                if cut != "before":
                    with closing(pymysql.connect(**db_config)) as db:
                        result = apply(db, 1, key, data["units"])
                if cut in ("before", "after"):
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_WR)
                    return
                self.reply(409 if result == "CONFLICT" else 200, result)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(method, key, units=7000, cut=""):
                with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as http:
                    http.request(method, "/attempts/" + key,
                                 json.dumps({"units": units}) if method == "POST" else None,
                                 {"Fixture-Cut": cut, "Content-Type": "application/json"})
                    result = http.getresponse()
                    return result.status, json.loads(result.read())

            def expect_disconnect(key, cut):
                try:
                    request("POST", key, cut=cut)
                except RemoteDisconnected:
                    return
                raise AssertionError("expected no HTTP status or body")

            try:
                assert request("POST", "A") == (200, "INSUFFICIENT")
                assert balance(obs, 1) == 1000
                assert reverse(obs, 1, 101, "cancel") == ("POSTED", 8000, "cancel")
                assert request("POST", "A") == (200, "INSUFFICIENT")
                assert request("POST", "A", 1) == (409, "CONFLICT")
                assert request("GET", "A") == (200, [7000, "INSUFFICIENT"])
                assert balance(obs, 1) == 9000
                # B stands for a new, explicitly confirmed attempt, not an automatic new ID.
                expect_disconnect("B", "before")
                assert request("GET", "B") == (404, None) and balance(obs, 1) == 9000
                expect_disconnect("B", "after")
                assert request("GET", "B") == (200, [7000, "SPENT"])
                assert request("POST", "B") == (200, "SPENT")
                assert request("POST", "B", 1) == (409, "CONFLICT")
                assert balance(obs, 1) == 2000 and credits(obs, 1) == ((101, 8000),)
                assert read(obs, "SELECT request_id,result FROM spend_receipt ORDER BY request_id") == (
                    (b"A", "INSUFFICIENT"), (b"B", "SPENT"))
                assert balance(obs, 2) == 77 and lookup(obs, 2, b"B") is None
            finally:
                server.shutdown()
                thread.join(timeout=5)
                assert not thread.is_alive()
        print("MySQL + loopback HTTP: A stays INSUFFICIENT after 1000 -> 9000; "
              "B no reply before write -> absent, original B no reply after commit -> SPENT; "
              "original B replay returns SPENT, changed amount rejected, balance 2000 once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
