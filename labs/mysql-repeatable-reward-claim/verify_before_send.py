"""Process death before the first send, followed by two approved same-operation retries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import ThreadingHTTPServer
from multiprocessing import get_context
from pathlib import Path
import signal
import sys
from threading import Thread
from time import monotonic, sleep

import pymysql

from cancel_external import cancel
from verify import execute as sql, interrupt, main, tx
from verify_external import (RECEIPT_FIELDS, SCOPE, call, complete, make_handler,
                             reject_cross_read, start, take_for_send)
from verify_external_void import prepare

OP = "BEFORE-SEND"


def recover(db, port, operation, approved):
    """Caller supplies a trusted, already verified retry scope, never a client instruction."""
    # The ID and numeric fields must match exactly, including types and trailing spaces.
    if not isinstance(approved, tuple) or len(approved) != 5 or any(type(v) is not int for v in approved[1:]):
        return "NOT_APPROVED"
    # Read one committed snapshot. A concurrent DONE after this read is possible.
    rows = sql(db, """SELECT i.operation,i.member,i.task,i.round_no,i.points
                      FROM claim_side.intent i JOIN claim_side.progress p USING (member,task)
                      WHERE i.operation=%s AND i.member=%s AND i.task=%s
                        AND i.round_no=p.next_round AND i.state='IN_DOUBT'""", (operation, *SCOPE))
    if not rows:
        return "NOT_PENDING"
    key, *values = rows[0]
    if key != operation or approved != (key, *values):
        return "NOT_APPROVED"
    # No transaction spans the HTTP request. Both workers may submit, even after a 404.
    response = call(port, "POST", key, dict(zip(RECEIPT_FIELDS, values)))
    return complete(db, key, response)


def first_sender(cfg, port, pipe):
    with pipe, closing(pymysql.connect(**cfg)) as db:
        payload = take_for_send(db, OP)
        assert payload is not None
        pipe.send("committed")
        if pipe.recv() == "send":
            call(port, "POST", OP, payload)


def crash_before_post(cfg, port, observer):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        sender = ctx.Process(target=first_sender, args=(cfg, port, child))
        sender.start()
        try:
            child.close()
            assert parent.poll(8) and parent.recv() == "committed"
            assert sql(observer, "SELECT operation,state FROM claim_side.intent") == ((OP, "IN_DOUBT"),)
            assert sender.is_alive()
            sender.kill()
            sender.join(timeout=4)
            assert sender.exitcode == -signal.SIGKILL
            print(f"sender pid={sender.pid} joined after SIGKILL")
        finally:
            if sender.is_alive():
                sender.kill()
                sender.join(timeout=4)
            sender.close()


def wait_for_two(db, schema, table):
    """Require two distinct DB sessions blocked on this fixture's row, not just two futures."""
    until = monotonic() + 2
    while monotonic() < until:
        count, = sql(db, """SELECT COUNT(DISTINCT w.REQUESTING_THREAD_ID)
                     FROM performance_schema.data_lock_waits w
                     JOIN performance_schema.threads t ON t.THREAD_ID=w.BLOCKING_THREAD_ID
                     JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                     WHERE t.PROCESSLIST_ID=CONNECTION_ID()
                       AND l.OBJECT_SCHEMA=%s AND l.OBJECT_NAME=%s""", (schema, table))[0]
        if count == 2:
            return
        sleep(.01)
    raise AssertionError(f"missing concurrent waits on {schema}.{table}")


def exercise(cfg, _data):
    claim, wallet = prepare(cfg)
    trace = []
    approval = (OP, 7, 42, 1, 5)  # Synthetic independent decision for this operation only.
    with (ThreadingHTTPServer(("127.0.0.1", 0), make_handler(wallet, trace)) as server,
          closing(pymysql.connect(**claim)) as owner,
          closing(pymysql.connect(**cfg)) as observer,
          closing(pymysql.connect(**cfg)) as gate):
        assert sql(observer, "SELECT VERSION()") == (("8.0.46",),)
        reject_cross_read(owner, "points_side.credit")
        port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def retry():
            with closing(pymysql.connect(**claim)) as db:
                return recover(db, port, OP, approval)

        try:
            assert start(owner, 1, OP) == "READY"
            crash_before_post(claim, port, observer)
            query = call(port, "GET", OP)
            assert query == (404, {"state": "NOT_VISIBLE"})
            assert complete(owner, OP, query) == "UNCONFIRMED"
            assert cancel(owner, OP, b"late-void") == "RECONCILE_FIRST"
            assert take_for_send(owner, OP) is None
            assert start(owner, 1, "NEW-ID") == "ROUND_HAS_INTENT"
            assert start(owner, 2, "SKIP") == "ROUND_NOT_AVAILABLE"
            for denied in (None, ("OTHER", *approval[1:]), (OP, 8, 42, 1, 5), (OP, 7, 43, 1, 5),
                           (OP, 7, 42, 2, 5), (OP, 7, 42, True, 5), (*approval[:-1], 6)):
                assert recover(owner, port, OP, denied) == "NOT_APPROVED"
            assert recover(owner, port, OP + " ", approval) == "NOT_APPROVED"
            assert trace == [("GET", OP, 1)]
            assert not sql(observer, "SELECT * FROM points_side.credit")
            assert not sql(observer, "SELECT * FROM claim_side.authorization_void")
            assert sql(observer, "SELECT points FROM points_side.balance") == ((0,),)
            assert sql(observer, "SELECT accrued,next_round FROM claim_side.progress") == ((110, 1),)
            assert start(owner, 1, OP) == "IN_DOUBT"
            print("PASS before send: GET=404 POST=0 credits=0 balance=0 IN_DOUBT 110/10")

            # Test gates only. No business connection has access to both schemas.
            with ThreadPoolExecutor(max_workers=2) as pool:
                with tx(gate):
                    sql(gate, "SELECT * FROM claim_side.progress WHERE member=7 AND task=42 FOR UPDATE")
                    with tx(observer):
                        sql(observer, "SELECT * FROM points_side.balance WHERE member=7 FOR UPDATE")
                        jobs = [pool.submit(retry) for _ in range(2)]
                        wait_for_two(observer, "points_side", "balance")
                    wait_for_two(gate, "claim_side", "progress")
                    assert sql(observer, "SELECT state FROM claim_side.intent") == (("IN_DOUBT",),)
                    assert sql(observer, "SELECT points FROM points_side.balance") == ((5,),)
                results = sorted(job.result(timeout=5) for job in jobs)
            assert results == ["DONE", "REPLAY_DONE"]
            assert recover(owner, port, OP, approval) == "NOT_PENDING"
            assert trace == [("GET", OP, 1), ("POST", OP, "CONFIRMED"), ("POST", OP, "CONFIRMED")]
            assert complete(owner, OP, call(port, "GET", OP)) == "REPLAY_DONE"
            assert start(owner, 2, OP) == "KEY_CONFLICT"
            assert sql(observer, """SELECT operation,member,task,round_no,points,balance_after
                                    FROM points_side.credit""") == ((*approval, 5),)
            assert sql(observer, "SELECT points FROM points_side.balance") == ((5,),)
            assert sql(observer, "SELECT operation,state FROM claim_side.intent") == ((OP, "DONE"),)
            assert sql(observer, "SELECT accrued,next_round FROM claim_side.progress") == ((110, 2),)
            print("PASS concurrent retry: balance waiters=2 progress waiters=2 POST=2 DONE+REPLAY_DONE")
            print("PASS final: credits=1 balance=5 next_round=2 110/20")
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Requires assertions enabled")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
