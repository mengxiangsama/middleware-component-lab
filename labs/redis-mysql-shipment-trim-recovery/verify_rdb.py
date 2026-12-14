"""Restore an old Redis snapshot twice while the MySQL shipment ledger stays current."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify_restart import ack, read, ticket
from verify_trim import GROUP, LAB, STREAM, apply_local, interrupt, isolated_redis, main, publish_ready, sql


def finish(db, call, worker, stream_id, task_id):
    """Use the worker's own identity, never borrow another consumer's ACK ticket."""
    pending = call("XPENDING", STREAM, GROUP, stream_id, stream_id, 1)
    if not pending or pending[0][1] != worker:
        return "LOST", 0
    delivery = STREAM, GROUP, stream_id, worker, pending[0][3]
    result = apply_local(db, task_id)
    if result not in ("DONE", "REPLAY"):
        return result, 0
    return result, ack(call, delivery)


def effects(db):
    return sql(db, "SELECT task_id,parcel_count FROM shipment_effect ORDER BY task_id")


def exercise(cfg, redis, cli, root):
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db, "SELECT VERSION(),@@default_storage_engine") == (("8.0.46", "InnoDB"),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE shipment_rdb_fixture")
        sql(db, "USE shipment_rdb_fixture")
        for statement in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            sql(db, statement)
        sql(db, """INSERT INTO shipment_task VALUES
                   (101,'READY','2000-01-01'), (104,'RUNNING','2000-01-01'),
                   (105,'READY',UTC_TIMESTAMP() + INTERVAL 1 DAY)""")
        live = root / "original"
        live.mkdir()
        with isolated_redis(redis, cli, live) as call:
            assert call("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
            assert call("XADD", STREAM, "1-0", "task_id", 101) == "1-0"
            assert read(call, STREAM, worker="original") == [("1-0", 101)]
            stale = ticket(call, STREAM, "1-0")
            assert stale == (STREAM, GROUP, "1-0", "original", 1)
            # Manual snapshot of our disposable server. No automatic saves or AOF.
            assert call("SAVE") == "OK"
            snapshot = (live / "dump.rdb").read_bytes()
            assert snapshot.startswith(b"REDIS")
            assert finish(db, call, "original", "1-0", 101) == ("DONE", 1)
            sql(db, "INSERT INTO shipment_task VALUES (102,'READY','2000-01-01')")
            assert call("XADD", STREAM, "2-0", "task_id", 102) == "2-0"
            assert read(call, STREAM, worker="original") == [("2-0", 102)]
            assert call("XPENDING", STREAM, GROUP)[0] == 1
            assert ticket(call, STREAM, "2-0")[3:] == ("original", 1)
            assert effects(db) == ((101, 1),)
            print("PASS before restore: 101 committed and ACKed, 102 delivered and pending")

    cfg = dict(cfg, database="shipment_rdb_fixture")
    for attempt in (1, 2):
        target = root / f"restored-{attempt}"
        target.mkdir()
        (target / "dump.rdb").write_bytes(snapshot)
        # The old publishers and consumers have stopped before each restore.
        worker = f"recovery-{attempt}"
        with closing(pymysql.connect(**cfg)) as db, isolated_redis(redis, cli, target) as call:
            assert call("XRANGE", STREAM, "-", "+") == [["1-0", ["task_id", "101"]]]
            assert call("XPENDING", STREAM, GROUP)[0] == 1
            assert ticket(call, STREAM, "1-0") == stale
            assert not read(call, STREAM, worker=worker)
            # Only one fixture entry; zero idle is safe here because of the quiesced workers.
            claimed = call("XAUTOCLAIM", STREAM, GROUP, worker, 0, "0-0", "COUNT", 10)
            assert claimed == ["0-0", [["1-0", ["task_id", "101"]]], []]
            stream_id, (_, task) = claimed[1][0]
            owned = ticket(call, STREAM, stream_id)
            assert owned[3:] == (worker, 2) and ack(call, stale) == 0

            assert finish(db, call, "original", stream_id, int(task)) == ("LOST", 0)
            if attempt == 1:
                # Fixture-only fault and repair using the known pre-fault value.
                assert effects(db) == ((101, 1),)
                sql(db, "UPDATE shipment_effect SET parcel_count=2 WHERE task_id=101")
                try:
                    finish(db, call, worker, stream_id, int(task))
                except ValueError as exc:
                    assert str(exc) == "DONE without matching local effect"
                else:
                    raise AssertionError("inconsistent DONE was accepted")
                assert ticket(call, STREAM, stream_id) == owned
                assert effects(db) == ((101, 2),)
                sql(db, "UPDATE shipment_effect SET parcel_count=1 WHERE task_id=101")
                print("PASS old RDB: pending 101 returned, 102 missing; mismatched receipt kept 101 pending")

            assert finish(db, call, worker, stream_id, int(task)) == ("REPLAY", 1)
            assert call("XPENDING", STREAM, GROUP)[0] == 0
            assert not read(call, STREAM, worker=worker)
            if attempt == 1:
                assert effects(db) == ((101, 1),)
                assert sql(db, "SELECT status FROM shipment_task WHERE task_id=102") == (("READY",),)
                # Simulate a second scan before the first notification is processed.
                queued = publish_ready(db, call) + publish_ready(db, call)
                assert [n for n, _ in queued] == [102, 102] and queued[0][1] != queued[1][1]
                rows = read(call, STREAM, worker=worker)
                assert rows == [(sid, n) for n, sid in queued]
                for (sid, task_id), expected in zip(rows, ("DONE", "REPLAY")):
                    current = ticket(call, STREAM, sid)
                    assert current[3:] == (worker, 1)
                    assert finish(db, call, worker, sid, task_id) == (expected, 1)
                print("PASS pending=0 but MySQL 102 READY; two scans yielded DONE then REPLAY")
            assert not publish_ready(db, call)
            assert call("XPENDING", STREAM, GROUP)[0] == 0
            with closing(pymysql.connect(**cfg)) as observer:
                assert effects(observer) == ((101, 1), (102, 1))
                assert sql(observer, "SELECT task_id,status FROM shipment_task ORDER BY task_id") == (
                    (101, "DONE"), (102, "DONE"), (104, "RUNNING"), (105, "READY"))
    print("PASS second restore: 101 replayed, no republish, effects=101:1,102:1; 104/105 untouched")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions for the RDB lab")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysqld, mysql_root, library, redis, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld, mysql_root, library, exercise=lambda cfg, _: exercise(cfg, redis, cli, root))
