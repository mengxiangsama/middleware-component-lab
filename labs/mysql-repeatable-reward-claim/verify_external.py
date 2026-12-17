"""Real loopback HTTP and two independent MySQL transaction boundaries, synthetic points."""
from contextlib import closing
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import signal
import socket
import sys
from threading import Thread
from urllib.parse import quote, unquote

import pymysql
from verify import execute as sql, interrupt, main, tx

SCOPE = (7, 42)
RECEIPT_FIELDS = ("member", "task", "round", "points")

DDL = (
    """CREATE TABLE claim_side.progress (
       member BIGINT NOT NULL, task BIGINT NOT NULL, accrued INT NOT NULL, next_round INT NOT NULL,
       PRIMARY KEY(member,task)) ENGINE=InnoDB""",
    """CREATE TABLE claim_side.intent (
       member BIGINT NOT NULL, task BIGINT NOT NULL, round_no INT NOT NULL,
       operation VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
       points INT NOT NULL CHECK(points>0), state ENUM('READY','IN_DOUBT','DONE') NOT NULL,
       PRIMARY KEY(member,task,round_no), UNIQUE KEY(operation)) ENGINE=InnoDB""",
    """CREATE TABLE points_side.balance (
       member BIGINT PRIMARY KEY, points INT NOT NULL) ENGINE=InnoDB""",
    """CREATE TABLE points_side.credit (
       operation VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
       member BIGINT NOT NULL, task BIGINT NOT NULL, round_no INT NOT NULL,
       points INT NOT NULL CHECK(points>0), balance_after INT NULL) ENGINE=InnoDB""",
)


def lock_progress(db):
    return sql(db, """SELECT accrued,next_round FROM claim_side.progress
                      WHERE member=%s AND task=%s FOR UPDATE""", SCOPE)[0]


def start(db, target_round, operation):
    with tx(db):
        accrued, current = lock_progress(db)
        old = sql(db, """SELECT member,task,round_no,state FROM claim_side.intent
                         WHERE operation=%s FOR UPDATE""", (operation,))
        if old:
            member, task, stored_round, state = old[0]
            return state if (member, task, stored_round) == (*SCOPE, target_round) else "KEY_CONFLICT"
        if target_round != current or accrued < target_round * 10:
            return "ROUND_NOT_AVAILABLE"
        existing = sql(db, """SELECT operation FROM claim_side.intent
                             WHERE member=%s AND task=%s AND round_no=%s FOR UPDATE""", (*SCOPE, target_round))
        if existing:
            return "ROUND_HAS_INTENT"
        # This row is the durable single-item outbox; freeze server-side rule output at admission.
        sql(db, "INSERT INTO claim_side.intent VALUES (%s,%s,%s,%s,%s,'READY')",
            (*SCOPE, target_round, operation, 5 * target_round))
    return "READY"


def take_for_send(db, operation, *, staged=lambda: None):
    with tx(db):
        row = sql(db, """SELECT member,task,round_no,points,state FROM claim_side.intent
                         WHERE operation=%s FOR UPDATE""", (operation,))
        if not row or row[0][-1] != "READY":
            return None
        sql(db, "UPDATE claim_side.intent SET state='IN_DOUBT' WHERE operation=%s", (operation,))
        staged()
    # Commit uncertainty before I/O so crashes cannot turn this back into a fresh operation.
    return dict(zip(RECEIPT_FIELDS, row[0][:4]))


class BalanceMismatch(Exception):
    """Abort both writes when a credit does not change the intended balance."""


def wallet_credit(db, operation, payload):
    with tx(db):
        account = sql(db, "SELECT points FROM points_side.balance WHERE member=%s FOR UPDATE",
                      (payload[0],))
        previous = sql(db, """SELECT member,task,round_no,points,balance_after
                              FROM points_side.credit WHERE operation=%s FOR UPDATE""", (operation,))
        if previous:
            if previous[0][:4] != payload:
                return "CONFLICT"
            return "CONFIRMED" if previous[0][4] is not None else "UNVERIFIED"
        if not account:
            return "ACCOUNT_MISSING"
        expected = account[0][0] + payload[3]
        sql(db, """INSERT INTO points_side.credit
                   (operation,member,task,round_no,points,balance_after) VALUES (%s,%s,%s,%s,%s,%s)""",
            (operation, *payload, expected))
        with db.cursor() as cursor:
            changed = cursor.execute("UPDATE points_side.balance SET points=points+%s WHERE member=%s",
                                     (payload[3], payload[0]))
        actual = sql(db, "SELECT points FROM points_side.balance WHERE member=%s FOR UPDATE",
                     (payload[0],))
        if changed != 1 or actual != ((expected,),):
            raise BalanceMismatch
    return "CONFIRMED"


def make_handler(cfg, trace):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, data):
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def operation(self):
            return unquote(self.path.removeprefix("/credits/"))

        def do_POST(self):
            operation = self.operation()
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            payload = tuple(data[k] for k in RECEIPT_FIELDS)
            with closing(pymysql.connect(**cfg)) as wallet:
                try:
                    outcome = wallet_credit(wallet, operation, payload)
                except BalanceMismatch:
                    outcome = "BALANCE_MISMATCH"
            trace.append(("POST", operation, outcome))
            if operation == "CLICK-A" and trace.count(("POST", operation, outcome)) == 1:
                # Commit happened on the service side, but no response bytes will be sent.
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            data.update(operation=operation, state=outcome)
            self.reply(200 if outcome == "CONFIRMED" else 409, data)

        def do_GET(self):
            operation = self.operation()
            with closing(pymysql.connect(**cfg)) as wallet:
                rows = sql(wallet, """SELECT member,task,round_no,points,balance_after FROM points_side.credit
                                       WHERE operation=%s""", (operation,))
            # Simulate the first read not yet visible and the second a bad receipt, not DB mutations.
            seen = sum(method == "GET" and op == operation for method, op, _ in trace)
            trace.append(("GET", operation, seen + 1))
            if not rows or (operation == "CLICK-A" and seen == 0):
                self.reply(404, {"state": "NOT_VISIBLE"})
                return
            if rows[0][4] is None:
                self.reply(409, {"state": "UNVERIFIED"})
                return
            data = dict(zip(RECEIPT_FIELDS, rows[0][:4]), operation=operation, state="CONFIRMED")
            if operation == "CLICK-A" and seen == 1:
                data["points"] += 1
            self.reply(200, data)
    return Handler


def call(port, method, operation, payload=None):
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
        conn.request(method, "/credits/" + quote(operation, safe=""),
                     None if payload is None else json.dumps(payload),
                     {"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())


def complete(db, operation, response, *, abort=False):
    code, receipt = response
    if code != 200 or receipt.get("operation") != operation or receipt.get("state") != "CONFIRMED":
        return "UNCONFIRMED"
    values = tuple(receipt.get(k) for k in RECEIPT_FIELDS)
    if any(type(n) is not int for n in values):
        return "INCONSISTENT"
    with tx(db):
        _, current = lock_progress(db)
        old = sql(db, """SELECT member,task,round_no,points,state FROM claim_side.intent
                         WHERE operation=%s FOR UPDATE""", (operation,))
        if not old or old[0][:4] != values or values[:2] != SCOPE:
            return "INCONSISTENT"
        if old[0][-1] == "DONE":
            return "REPLAY_DONE"
        if old[0][-1] != "IN_DOUBT" or current != values[2]:
            return "INCONSISTENT"
        sql(db, "UPDATE claim_side.intent SET state='DONE' WHERE operation=%s", (operation,))
        sql(db, """UPDATE claim_side.progress SET next_round=next_round+1
                   WHERE member=%s AND task=%s""", SCOPE)
        if abort:
            raise InterruptedError("fixture failed after both local writes")
    return "DONE"


def reject_cross_read(db, table):
    try:
        # Literal names from this fixture only, not request input.
        sql(db, f"SELECT COUNT(*) FROM {table}")
    except pymysql.err.OperationalError as error:
        assert error.args[0] == 1142, error
    else:
        raise AssertionError("each service must use a schema-scoped login")


def exercise_missing_account(cfg, claim_cfg, worker, auditor, snapshot, port):
    """Simulate a damaged account after two valid rounds. Repair is fixture-only."""
    op = "CLICK-C"
    assert start(worker, 3, op) == "READY"
    request = take_for_send(worker, op)
    assert request == {"member": 7, "task": 42, "round": 3, "points": 15}
    with closing(pymysql.connect(**cfg)) as operator:
        original = snapshot()
        assert original[2] == ((15,),)
        sql(operator, "DELETE FROM points_side.balance WHERE member=7")
        missing = call(port, "POST", op, request)
        assert missing[0] == 409 and missing[1]["state"] == "ACCOUNT_MISSING"
        assert complete(worker, op, missing) == "UNCONFIRMED"
        assert call(port, "GET", op)[0] == 404
        assert start(worker, 3, "OTHER") == "ROUND_HAS_INTENT"
        assert start(worker, 4, "OTHER") == "ROUND_NOT_AVAILABLE"
        assert take_for_send(worker, op) is None
        assert snapshot() == (original[0], original[1], (), original[3])
        assert original[0] == ((110, 3),) and original[1][-1] == (op, "IN_DOUBT")
        print("PASS missing: POST=409 GET=404, no new credit, IN_DOUBT, 110/30")

        # Restore the audited pre-failure balance, never assume zero for a missing account.
        sql(operator, "INSERT INTO points_side.balance VALUES (7,%s)", (original[2][0][0],))
        for expression in ("OLD.points", "OLD.points+1"):
            # Constant test expressions only. Exercise zero affected rows and a wrong delta.
            sql(operator, f"""CREATE TRIGGER points_side.distort BEFORE UPDATE ON points_side.balance
                              FOR EACH ROW SET NEW.points={expression}""")
            try:
                bad = call(port, "POST", op, request)
                assert bad[0] == 409 and bad[1]["state"] == "BALANCE_MISMATCH"
                assert complete(worker, op, bad) == "UNCONFIRMED"
                assert call(port, "GET", op)[0] == 404 and snapshot() == original
            finally:
                sql(operator, "DROP TRIGGER points_side.distort")
        print("PASS rollback: +0 and +1 instead of +15 rejected, balance=15, credits=2, 110/30")

        # An operator has reconciled the account. Re-read the frozen intent on a fresh
        # connection. This fixture explicitly guarantees durable same-ID deduplication.
        with closing(pymysql.connect(**claim_cfg)) as recovery:
            row, = sql(recovery, """SELECT member,task,round_no,points FROM claim_side.intent
                                   WHERE operation=%s AND member=%s AND task=%s
                                   AND state='IN_DOUBT'""", (op, *SCOPE))
        restored = dict(zip(RECEIPT_FIELDS, row))
        assert restored == request
        response = call(port, "POST", op, restored)
        assert response[0] == 200 and response[1]["state"] == "CONFIRMED"
        assert call(port, "POST", op, request) == response
        assert call(port, "POST", op, dict(request, points=16))[0] == 409
        receipt = call(port, "GET", op)
        assert receipt == response and complete(worker, op, receipt) == "DONE"
        assert complete(worker, op, receipt) == "REPLAY_DONE"
        assert snapshot() == (((110, 4),), (("CLICK-A", "DONE"), ("CLICK-B", "DONE"), (op, "DONE")),
                              ((30,),), (("CLICK-A", 1, 5), ("CLICK-B", 2, 10), (op, 3, 15)))
        assert sql(auditor, "SELECT balance_after FROM points_side.credit ORDER BY operation") == (
            (5,), (15,), (30,))
        print("PASS repair: reloaded intent, same-ID retry and replay, changed amount=409, balance=30, credits=3, 110/40")

        # A pre-fix ledger entry without proof must not confirm a round or trigger another grant.
        old = "CLICK-D"
        assert start(worker, 4, old) == "READY"
        fourth = take_for_send(worker, old)
        sql(operator, """INSERT INTO points_side.credit (operation,member,task,round_no,points)
                         VALUES ('CLICK-D',7,42,4,20)""")
        pending = snapshot()
        for result in (call(port, "GET", old), call(port, "POST", old, fourth)):
            assert result[0] == 409 and result[1]["state"] == "UNVERIFIED"
            assert complete(worker, old, result) == "UNCONFIRMED"
        assert snapshot() == pending and pending[2] == ((30,),)
        assert start(worker, 4, old) == "IN_DOUBT" and pending[0] == ((110, 4),)
        print("PASS legacy: no balance evidence, GET=409 POST=409, balance=30, IN_DOUBT, 110/40")


def exercise(cfg, _data):
    claim_cfg = dict(cfg, user="lab_claim", password=secrets.token_hex(18))
    wallet_cfg = dict(cfg, user="lab_points", password=secrets.token_hex(18))
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        sql(db, "CREATE DATABASE claim_side")
        sql(db, "CREATE DATABASE points_side")
        for command in DDL:
            sql(db, command)
        sql(db, "INSERT INTO claim_side.progress VALUES (7,42,110,1)")
        sql(db, "INSERT INTO points_side.balance VALUES (7,0)")
        sql(db, "CREATE USER 'lab_claim'@'localhost' IDENTIFIED BY %s", (claim_cfg["password"],))
        sql(db, "CREATE USER 'lab_points'@'localhost' IDENTIFIED BY %s", (wallet_cfg["password"],))
        sql(db, "GRANT SELECT, INSERT, UPDATE ON claim_side.* TO 'lab_claim'@'localhost'")
        sql(db, "GRANT SELECT, INSERT, UPDATE ON points_side.* TO 'lab_points'@'localhost'")
    with closing(pymysql.connect(**wallet_cfg)) as service:
        reject_cross_read(service, "claim_side.intent")
    with closing(pymysql.connect(**claim_cfg)) as db:
        reject_cross_read(db, "points_side.credit")
        assert start(db, 1, "CLICK-A") == "READY"
        request = take_for_send(db, "CLICK-A")
        assert request == {"member": 7, "task": 42, "round": 1, "points": 5}

    trace = []
    with HTTPServer(("127.0.0.1", 0), make_handler(wallet_cfg, trace)) as server:
        port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            try:
                call(port, "POST", "CLICK-A", request)
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("expected real EOF before status")
            # A fresh DB connection handles recovery without relying on the sender's memory.
            with (closing(pymysql.connect(**claim_cfg)) as worker,
                  closing(pymysql.connect(**cfg)) as auditor):
                def snapshot():
                    return (
                        sql(auditor, "SELECT accrued,next_round FROM claim_side.progress"),
                        sql(auditor, "SELECT operation,state FROM claim_side.intent ORDER BY operation"),
                        sql(auditor, "SELECT points FROM points_side.balance"),
                        sql(auditor, "SELECT operation,round_no,points FROM points_side.credit ORDER BY operation"),
                    )
                pending = (((110, 1),), (("CLICK-A", "IN_DOUBT"),), ((5,),), (("CLICK-A", 1, 5),))
                assert snapshot() == pending
                assert start(worker, 1, "CLICK-A") == "IN_DOUBT"
                assert start(worker, 2, "CLICK-A") == "KEY_CONFLICT"
                assert start(worker, 1, "CLICK-NEW") == "ROUND_HAS_INTENT"
                assert start(worker, 2, "CLICK-NEW") == "ROUND_NOT_AVAILABLE"
                assert take_for_send(worker, "CLICK-A") is None
                missing = call(port, "GET", "CLICK-A")
                assert missing[0] == 404 and complete(worker, "CLICK-A", missing) == "UNCONFIRMED"
                wrong = call(port, "GET", "CLICK-A")
                assert wrong[1]["points"] == 6 and complete(worker, "CLICK-A", wrong) == "INCONSISTENT"
                assert snapshot() == pending
                valid = call(port, "GET", "CLICK-A")
                try:
                    complete(worker, "CLICK-A", valid, abort=True)
                except InterruptedError:
                    pass
                else:
                    raise AssertionError("expected simulated local write interruption")
                assert snapshot() == pending
                assert complete(worker, "CLICK-A", call(port, "GET", "CLICK-A")) == "DONE"
                assert complete(worker, "CLICK-A", valid) == "REPLAY_DONE"
                assert start(worker, 1, "CLICK-A") == "DONE"
                assert snapshot() == (((110, 2),), (("CLICK-A", "DONE"),), ((5,),), (("CLICK-A", 1, 5),))

                assert start(worker, 2, "CLICK-B") == "READY"
                second = take_for_send(worker, "CLICK-B")
                assert second == {"member": 7, "task": 42, "round": 2, "points": 10}
                assert complete(worker, "CLICK-B", call(port, "POST", "CLICK-B", second)) == "DONE"
                assert snapshot() == (
                    ((110, 3),), (("CLICK-A", "DONE"), ("CLICK-B", "DONE")), ((15,),),
                    (("CLICK-A", 1, 5), ("CLICK-B", 2, 10)),
                )
                assert trace == [("POST", "CLICK-A", "CONFIRMED"),
                                 *(("GET", "CLICK-A", i) for i in range(1, 5)),
                                 ("POST", "CLICK-B", "CONFIRMED")]
                print("MySQL 8.0.46; cross-schema reads blocked for both service logins (1142)")
                print("POST CLICK-A committed 5 before EOF; 404, wrong 6, and local rollback keep 110/10")
                print("GET original confirmed +5 once -> 110/20; explicit CLICK-B +10 -> 110/30; 2 credits, 15 total")
                print(f"HTTP trace: {trace}")
                exercise_missing_account(cfg, claim_cfg, worker, auditor, snapshot, port)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
