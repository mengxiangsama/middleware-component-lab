"""Kill a sender at two boundaries; recover through real MySQL and loopback HTTP."""
from contextlib import closing
from http.server import HTTPServer
from multiprocessing import get_context
from pathlib import Path
from threading import Event, Thread
import json
import signal
import sys
import time

import pymysql
from dispatch_http import Fixture, post_once, query_original
from dispatch_recovery import claim, enqueue, finish
from run_lab import perform, request_row, totals
from verify import interrupt, main

HERE = Path(__file__).parent
SEND_PATH = "/fixture/refunds"


class CrashFixture(Fixture):
    def do_POST(self):
        received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.events.append(("POST", self.path, received))
        if self.path != SEND_PATH or received != self.server.expected or self.server.accepted:
            return self.reply(409, {})
        self.server.accepted = received
        self.server.received.set()
        # Never deliver an acknowledgment at this cutpoint.
        self.server.release.wait(10)
        self.close_connection = True

    def do_GET(self):
        self.server.events.append(("GET", self.path))
        if not self.server.accepted or self.path != SEND_PATH + "/" + self.server.accepted["ref"]:
            return self.reply(404, {"state": "NOT_VISIBLE"})
        self.reply(200, self.server.accepted | {"state": "SUCCEEDED"})


def sender(cfg, payment, port, pipe):
    task = perform(cfg, claim, payment, b"A", 2000)
    assert task[0] == "send_original"
    pipe.send(task)  # This notification is after the MySQL COMMIT.
    if pipe.recv() == "post":
        post_once(port, payload(payment))
    raise AssertionError("sender should have been killed")


def payload(payment):
    return {"ref": f"p{payment}-A", "trade": f"trade-{payment}", "currency": "CNY", "amount": 6000}


def crash_sender(cfg, payment, fixture, after_receive):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        proc = ctx.Process(target=sender, args=(cfg, payment, fixture.server_port, child))
        proc.start()
        child.close()
        try:
            assert parent.poll(7), "sender did not commit first-send admission"
            task = parent.recv()
            assert task == ("send_original", 1, payload(payment)["ref"].encode())
            if after_receive:
                parent.send("post")
                assert fixture.received.wait(3), "fixture did not record POST"
            else:
                assert not fixture.received.is_set() and not fixture.events
            assert proc.is_alive()
            proc.kill()
            proc.join(5)
            assert proc.exitcode == -signal.SIGKILL
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join(5)
            fixture.release.set()
            proc.close()
    return task


def recover(cfg, payment):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        task = perform(cfg, claim, payment, b"A", 5000)
        if task != ("busy",):
            return task
        time.sleep(.03)
    raise AssertionError("sender lease did not expire")


def case(cfg, obs, payment, after_receive):
    expected = payload(payment)
    with HTTPServer(("127.0.0.1", 0), CrashFixture) as fixture:
        fixture.expected, fixture.accepted, fixture.events = expected, None, []
        fixture.received, fixture.release = Event(), Event()
        thread = Thread(target=fixture.serve_forever, kwargs={"poll_interval": .05})
        thread.start()
        try:
            assert perform(cfg, enqueue, payment, b"A", 6000)[0] == "created"
            old = crash_sender(cfg, payment, fixture, after_receive)
            assert request_row(obs, payment, b"A") == (6000, "UNKNOWN", old[2])
            assert totals(obs, payment) == (6000, 0)
            assert perform(cfg, enqueue, payment, b"B", 4000) == ("over_budget",)
            task = recover(cfg, payment)
            assert task == ("query_original", 2, old[2]), task
            status, evidence = query_original(fixture.server_port, task[2])
            if after_receive:
                assert status == 200 and evidence.amount == 6000
                assert perform(cfg, finish, payment, b"A", old[1], evidence) == "stale"
                assert perform(cfg, finish, payment, b"A", task[1], evidence) == "done"
                assert perform(cfg, finish, payment, b"A", task[1], evidence) == "stale"
                assert totals(obs, payment) == (0, 6000)
                assert perform(cfg, claim, payment, b"A", 5000) == ("nothing",)
                assert perform(cfg, enqueue, payment, b"C", 3999)[0] == "created"
                assert totals(obs, payment) == (3999, 6000)
            else:
                assert (status, evidence) == (404, None)
                assert perform(cfg, finish, payment, b"A", task[1], evidence) == "still_unknown"
                assert request_row(obs, payment, b"A") == (6000, "UNKNOWN", old[2])
                assert totals(obs, payment) == (6000, 0)
                assert perform(cfg, enqueue, payment, b"B", 4000) == ("over_budget",)
                assert perform(cfg, claim, payment, b"A", 5000) == ("query_original", 3, old[2])
            expected_posts = [("POST", SEND_PATH, expected)] if after_receive else []
            assert fixture.events == expected_posts + [("GET", SEND_PATH + "/" + expected["ref"])]
            print(f"SIGKILL after {'fixture received' if after_receive else 'admission, before send'}:"
                  f" {len(expected_posts)} POST, 1 GET {expected['ref']}, HTTP {status}; "
                  f"{'6000 booked once, 3999 next allowed' if after_receive else '6000 held, 4000 rejected'}")
        finally:
            fixture.release.set()
            fixture.shutdown()
            thread.join()


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone() == ("8.0.46",)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_dispatch_crash_lab")
    cfg = dict(config, database="refund_dispatch_crash_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for source in ("schema.sql", "dispatch-schema.sql"):
            for ddl in (HERE / source).read_text().split(";"):
                if ddl.strip():
                    obs.execute(ddl)
        obs.execute("INSERT INTO captured_payment VALUES(1,'trade-1','CNY',9999),(2,'trade-2','CNY',9999)")
        case(cfg, obs, 1, True)
        case(cfg, obs, 2, False)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
