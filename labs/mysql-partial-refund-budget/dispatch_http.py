"""Loopback transport test only. No provider URLs, credentials or external requests."""
from contextlib import closing
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import signal
import socket
import sys
from threading import Thread
import time

import pymysql
from dispatch_recovery import claim, enqueue, finish
from run_lab import Evidence, perform, request_row, totals
from verify import interrupt, main

HERE = Path(__file__).parent
PAYLOAD = {"ref": "p1-A", "trade": "test-trade", "currency": "CNY", "amount": 6000}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, fields):
        body = json.dumps(fields).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.events.append(("POST", self.path, received))
        if self.path != "/fixture/refunds" or received != PAYLOAD:
            return self.reply(400, {})
        if self.server.accepted:
            return self.reply(409, {})
        self.server.accepted = dict(received)
        # Recorded by the fixture before the network response is lost.
        self.close_connection = True
        self.connection.shutdown(socket.SHUT_RDWR)

    def do_GET(self):
        self.server.events.append(("GET", self.path))
        if self.path != "/fixture/refunds/p1-A" or not self.server.accepted:
            return self.reply(404, {"state": "NOT_VISIBLE"})
        self.server.lookups += 1
        if self.server.lookups == 1:
            # Eventually visible, not a terminal rejection.
            return self.reply(404, {"state": "NOT_VISIBLE"})
        if self.server.lookups == 2:
            return self.reply(200, self.server.accepted | {"amount": 5999, "state": "SUCCEEDED"})
        return self.reply(200, self.server.accepted | {"state": "SUCCEEDED"})


def post_once(port, payload):
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
        conn.request("POST", "/fixture/refunds", json.dumps(payload),
                     {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            return response.status


def query_original(port, ref):
    # This example only builds URLs for locally generated ASCII fixture keys.
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
        conn.request("GET", "/fixture/refunds/" + ref.decode("ascii"))
        with conn.getresponse() as response:
            status, body = response.status, json.load(response)
    if status != 200 or body.get("state") not in ("SUCCEEDED", "REJECTED"):
        return status, None
    if (not all(isinstance(body.get(key), str) for key in ("trade", "currency", "ref"))
            or type(body.get("amount")) is not int):
        return status, None
    return status, Evidence(body["trade"].encode(), body["currency"], body["ref"].encode(),
                            body["amount"], body["state"])


def reclaim(cfg):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        task = perform(cfg, claim, 1, b"A", 5000)
        if task != ("busy",):
            return task
        time.sleep(.03)
    raise AssertionError("lease did not expire")


def verify_http(cfg, obs, fixture):
    port = fixture.server_port
    assert perform(cfg, enqueue, 1, b"A", 6000) == ("created", "HELD", b"p1-A")
    first = perform(cfg, claim, 1, b"A", 1000)
    assert first == ("send_original", 1, b"p1-A"), first
    try:
        post_once(port, PAYLOAD | {"ref": first[2].decode("ascii")})
    except RemoteDisconnected:
        pass
    else:
        raise AssertionError("the response should have been disconnected")
    assert fixture.accepted == PAYLOAD
    assert request_row(obs, 1, b"A") == (6000, "UNKNOWN", b"p1-A")

    task = reclaim(cfg)
    assert task == ("query_original", 2, first[2]), task
    status, evidence = query_original(port, task[2])
    assert (status, evidence) == (404, None)
    assert perform(cfg, finish, 1, b"A", task[1], evidence) == "still_unknown"
    assert totals(obs, 1) == (6000, 0)
    assert perform(cfg, enqueue, 1, b"B", 4000) == ("over_budget",)

    task = reclaim(cfg)
    assert task == ("query_original", 3, first[2]), task
    status, evidence = query_original(port, task[2])
    assert status == 200 and evidence.amount == 5999
    assert perform(cfg, finish, 1, b"A", task[1], evidence) == "needs_reconciliation"
    assert perform(cfg, finish, 1, b"A", task[1]) == "still_unknown"
    assert totals(obs, 1) == (6000, 0)

    task = reclaim(cfg)
    assert task == ("query_original", 4, first[2]), task
    status, evidence = query_original(port, task[2])
    assert status == 200 and evidence.amount == 6000
    assert perform(cfg, finish, 1, b"A", first[1], evidence) == "stale"
    assert perform(cfg, finish, 1, b"A", task[1], evidence) == "done"
    assert perform(cfg, finish, 1, b"A", task[1], evidence) == "stale"
    assert perform(cfg, claim, 1, b"A", 5000) == ("nothing",)
    assert totals(obs, 1) == (0, 6000)
    assert perform(cfg, enqueue, 1, b"C", 3999)[0] == "created"
    assert totals(obs, 1) == (3999, 6000)
    assert fixture.events == [("POST", "/fixture/refunds", PAYLOAD)] + [
        ("GET", "/fixture/refunds/p1-A")] * 3, fixture.events
    print("1 POST accepted before disconnect; 3 GETs on original p1-A, no more POST")
    print("404 / HTTP 200 with 5999: hold6000, competing4000 rejected; matching6000 booked once")
    print("Final: confirmed6000 and remaining budget3999 (subsequently reserved), no real payment channel")


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        assert cur.execute("SELECT VERSION()") == 1 and cur.fetchone() == ("8.0.46",)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_dispatch_http_lab")
    cfg = dict(config, database="refund_dispatch_http_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for filename in ("schema.sql", "dispatch-schema.sql"):
            for ddl in (HERE / filename).read_text().split(";"):
                if ddl.strip():
                    obs.execute(ddl)
        obs.execute("INSERT INTO captured_payment VALUES(1,'test-trade','CNY',9999)")
        with HTTPServer(("127.0.0.1", 0), Fixture) as fixture:
            fixture.accepted, fixture.events, fixture.lookups = None, [], 0
            thread = Thread(target=fixture.serve_forever, kwargs={"poll_interval": .05})
            thread.start()
            try:
                verify_http(cfg, obs, fixture)
            finally:
                fixture.shutdown()
                thread.join()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
