"""Real MySQL lock waits and a synthetic wallet reached only through HTTP."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import HTTPServer
from pathlib import Path
from queue import Queue
import secrets
import signal
import sys
from threading import Thread
from time import monotonic, sleep

import pymysql

from cancel_external import cancel
from verify import execute as sql, interrupt, main
from verify_external import DDL, call, complete, make_handler, reject_cross_read, start, take_for_send

HERE = Path(__file__).resolve().parent


def prepare(cfg):
    claim_cfg = dict(cfg, user="lab_claim", password=secrets.token_hex(18))
    wallet_cfg = dict(cfg, user="lab_points", password=secrets.token_hex(18))
    with closing(pymysql.connect(**cfg)) as db:
        for schema in ("claim_side", "points_side"):
            sql(db, "CREATE DATABASE " + schema)
        for command in DDL:
            sql(db, command)
        for command in filter(str.strip, (HERE / "external-void.sql").read_text().split(";")):
            sql(db, command)
        sql(db, "INSERT INTO claim_side.progress VALUES (7,42,110,1)")
        sql(db, "INSERT INTO points_side.balance VALUES (7,0)")
        for user_cfg, schema in ((claim_cfg, "claim_side"), (wallet_cfg, "points_side")):
            user = user_cfg["user"]
            sql(db, f"CREATE USER '{user}'@'localhost' IDENTIFIED BY %s", (user_cfg["password"],))
            sql(db, f"GRANT SELECT, INSERT, UPDATE ON {schema}.* TO '{user}'@'localhost'")
    with closing(pymysql.connect(**wallet_cfg)) as service:
        reject_cross_read(service, "claim_side.intent")

    return claim_cfg, wallet_cfg


def exercise(cfg, _data):
    claim_cfg, wallet_cfg = prepare(cfg)
    trace = []
    with (HTTPServer(("127.0.0.1", 0), make_handler(wallet_cfg, trace)) as server,
          closing(pymysql.connect(**claim_cfg)) as owner,
          closing(pymysql.connect(**cfg)) as observer,
          ThreadPoolExecutor(max_workers=1) as workers):
        reject_cross_read(owner, "points_side.credit")
        port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        holder_id = sql(owner, "SELECT CONNECTION_ID()")[0][0]

        def compete(lead, follow):
            ids = Queue()
            futures = []

            def run():
                with closing(pymysql.connect(**claim_cfg)) as db:
                    ids.put(sql(db, "SELECT CONNECTION_ID()")[0][0])
                    return follow(db)

            def wait():
                pending = workers.submit(run)
                futures.append(pending)
                waiting_id = ids.get(timeout=3)
                deadline = monotonic() + 4
                while not sql(observer, """SELECT 1 FROM performance_schema.data_lock_waits w
                      JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                      JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                      JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                      WHERE l.OBJECT_SCHEMA='claim_side' AND l.OBJECT_NAME='intent'
                        AND a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s""", (waiting_id, holder_id)):
                    assert not pending.done() and monotonic() < deadline, "missing intent lock wait"
                    sleep(.025)

            first = lead(wait)
            return first, futures[0].result(timeout=5)

        try:
            assert start(owner, 1, "SEND-WINS") == "READY"
            permit, refusal = compete(
                lambda staged: take_for_send(owner, "SEND-WINS", staged=staged),
                lambda db: cancel(db, "SEND-WINS", b"decision-after-send"),
            )
            assert permit == dict(member=7, task=42, round=1, points=5) and refusal == "RECONCILE_FIRST"
            assert call(port, "GET", "SEND-WINS")[0] == 404
            assert cancel(owner, "SEND-WINS", b"decision-after-send") == "RECONCILE_FIRST"
            assert not [entry for entry in trace if entry[0] == "POST"]
            assert complete(owner, "SEND-WINS", call(port, "POST", "SEND-WINS", permit)) == "DONE"
            assert cancel(owner, "SEND-WINS", b"decision-after-send") == "ALREADY_DONE"

            assert start(owner, 2, "CANCEL-WINS") == "READY"

            def abort():
                raise RuntimeError("abort cancellation")

            try:
                cancel(owner, "CANCEL-WINS", b"cancel-2", staged=abort)
            except RuntimeError as exc:
                assert str(exc) == "abort cancellation"
            else:
                raise AssertionError("cancellation did not roll back")
            assert start(owner, 2, "CANCEL-WINS") == "READY"
            assert not sql(observer, "SELECT * FROM claim_side.authorization_void")

            gone, permit = compete(
                lambda staged: cancel(owner, "CANCEL-WINS", b"cancel-2", staged=staged),
                lambda db: take_for_send(db, "CANCEL-WINS"),
            )
            assert gone == "CANCELLED" and permit is None
            assert cancel(owner, "CANCEL-WINS", b"cancel-2") == "REPLAY_CANCELLED"
            assert cancel(owner, "CANCEL-WINS", b"other") == "DECISION_CONFLICT"
            assert start(owner, 2, "CANCEL-WINS") == "CANCELLED"
            assert start(owner, 2, "NEW-KEY") == "ROUND_HAS_INTENT"
            assert start(owner, 3, "JUMP") == "ROUND_NOT_AVAILABLE"
            assert take_for_send(owner, "CANCEL-WINS") is None
            assert [(method, op) for method, op, _ in trace if method == "POST"] == [("POST", "SEND-WINS")]
            assert sql(observer, "SELECT points FROM points_side.balance") == ((5,),)
            assert sql(observer, "SELECT accrued,next_round FROM claim_side.progress") == ((110, 2),)
            assert sql(observer, "SELECT operation,decision_id FROM claim_side.authorization_void") == (
                ("CANCEL-WINS", b"cancel-2"),)
            print("Send boundary won: real GET 404 was not proof of cancellation; original HTTP send credited only 5.")
            print("Cancellation won: rollback then one durable decision, worker waited and did not send, round stays 2.")
            print("MySQL", sql(observer, "SELECT VERSION()")[0][0])
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
