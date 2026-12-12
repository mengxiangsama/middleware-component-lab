"""Rebuild an isolated non-persistent Redis while the MySQL task table survives."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify_trim import ACK, GROUP, LAB, STREAM, apply_local, interrupt, isolated_redis, main, sql


def wake_key(generation):
    return f"{STREAM}:g{generation}"


def read(call, key, group=GROUP, worker="worker"):
    rows = call("XREADGROUP", "GROUP", group, worker, "STREAMS", key, ">")
    return [(delivery_id, int(fields[1])) for _, items in rows or [] for delivery_id, fields in items]


def ticket(call, key, delivery_id, group=GROUP):
    row, = call("XPENDING", key, group, delivery_id, delivery_id, 1)
    return key, group, delivery_id, row[1], row[3]


def ack(call, delivery):
    key, group, delivery_id, worker, attempts = delivery
    return call("--eval", ACK, key, ",", group, delivery_id, worker, attempts)


def exercise(cfg, redis, cli, root):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE shipment_restart_fixture")
    cfg = dict(cfg, database="shipment_restart_fixture")
    with closing(pymysql.connect(**cfg)) as db:
        for statement in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            sql(db, statement)
        sql(db, """
            CREATE TABLE wake_generation (
                channel VARCHAR(32) PRIMARY KEY, generation BIGINT UNSIGNED NOT NULL
            ) ENGINE=InnoDB
        """)
        sql(db, "INSERT INTO wake_generation VALUES ('shipping',1)")
        sql(db, """INSERT INTO shipment_task VALUES
                   (101,'READY','2000-01-01'), (102,'READY','2000-01-01'),
                   (103,'READY','2000-01-01'), (104,'RUNNING','2000-01-01'),
                   (105,'READY',UTC_TIMESTAMP() + INTERVAL 1 DAY)""")
        old_key = wake_key(1)
        redis_data = root / "restart-data"
        redis_data.mkdir()
        # This harness disables AOF and RDB; two processes use the same directory.
        with isolated_redis(redis, cli, redis_data) as old:
            assert old("XGROUP", "CREATE", old_key, GROUP, "0-0", "MKSTREAM") == "OK"
            assert old("XADD", old_key, "1-0", "task_id", 101) == "1-0"
            assert old("XADD", old_key, "2-0", "task_id", 102) == "2-0"
            assert read(old, old_key) == [("1-0", 101), ("2-0", 102)]
            old_ticket = ticket(old, old_key, "1-0")
            assert old_ticket == (old_key, GROUP, "1-0", "worker", 1)
            assert apply_local(db, 102) == "DONE"  # Commit before ACK.
            assert old("XPENDING", old_key, GROUP)[0] == 2

    # Reopen the DB client; the MySQL server and committed tasks survived.
    with closing(pymysql.connect(**cfg)) as db, isolated_redis(redis, cli, redis_data) as new:
        assert new("EXISTS", old_key) == 0
        assert sql(db, "SELECT task_id,parcel_count FROM shipment_effect") == ((102, 1),)

        # Negative control only: rebuild at the old key and reproduce matching ID/owner/count.
        # Explicit IDs force the collision; this is not a claim that XADD * often reuses IDs.
        assert new("XGROUP", "CREATE", old_key, GROUP, "0-0", "MKSTREAM") == "OK"
        assert new("XADD", old_key, "1-0", "task_id", 103) == "1-0"
        assert read(new, old_key) == [("1-0", 103)]
        assert ticket(new, old_key, "1-0") == old_ticket
        assert ack(new, old_ticket) == 1
        assert new("XPENDING", old_key, GROUP)[0] == 0 and not read(new, old_key)
        assert sql(db, "SELECT status FROM shipment_task WHERE task_id=103") == (("READY",),)
        print("same key/ID/owner/count: late ACK hid task 103 from group, MySQL still READY")

        # Allocate once, persist on the unaffected DB before any new publication.
        # A repeated rebuild request with the same expected generation cannot advance it again.
        with db.cursor() as cur:
            update = ("UPDATE wake_generation SET generation=generation+1 "
                      "WHERE channel='shipping' AND generation=1")
            assert cur.execute(update) == 1
            assert cur.execute(update) == 0
        generation = sql(db, "SELECT generation FROM wake_generation WHERE channel='shipping'")[0][0]
        new_key = wake_key(generation)
        assert generation == 2
        ready = sql(db, """
            SELECT task_id FROM shipment_task
            WHERE status='READY' AND not_before <= UTC_TIMESTAMP(6)
            ORDER BY not_before, task_id
        """)
        assert ready == ((101,), (103,))
        expected = []
        for idx, (task_id,) in enumerate(ready, 1):
            delivery_id = new("XADD", new_key, f"{idx}-0", "task_id", task_id)
            expected.append((delivery_id, task_id))
        assert new("XGROUP", "CREATE", new_key, "wrong-tail", "$") == "OK"
        assert not read(new, new_key, group="wrong-tail"), "tail group unexpectedly saw the backlog"
        assert new("XGROUP", "CREATE", new_key, GROUP, "0-0") == "OK"
        assert read(new, new_key) == expected
        new_ticket = ticket(new, new_key, "1-0")
        assert new_ticket[1:] == old_ticket[1:] and new_ticket[0] != old_ticket[0]
        assert ack(new, old_ticket) == 0
        assert new("XPENDING", new_key, GROUP)[0] == 2
        print("new generation: group at $ skips 2 early messages; 0-0 reads both; old ACK touches neither")
        duplicate = new("XADD", new_key, "3-0", "task_id", 101)
        assert read(new, new_key) == [(duplicate, 101)]
        # Retry an old DONE notification too: it can be confirmed, but not applied again.
        done_again = new("XADD", new_key, "4-0", "task_id", 102)
        assert read(new, new_key) == [(done_again, 102)]
        results = []
        for delivery_id, task_id in expected + [(duplicate, 101), (done_again, 102)]:
            results.append(apply_local(db, task_id))
            assert ack(new, ticket(new, new_key, delivery_id)) == 1
        assert results == ["DONE", "DONE", "REPLAY", "REPLAY"]
        assert new("XPENDING", new_key, GROUP)[0] == 0
        assert sql(db, "SELECT task_id,status FROM shipment_task ORDER BY task_id") == (
            (101,"DONE"), (102,"DONE"), (103,"DONE"), (104,"RUNNING"), (105,"READY")
        )
        assert sql(db, "SELECT task_id,parcel_count FROM shipment_effect ORDER BY task_id") == (
            (101,1), (102,1), (103,1)
        )
        print("recovered 101/103 once, replayed 101/102, no work on RUNNING 104 or future 105")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysqld, mysql_root, library, redis, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld, mysql_root, library, exercise=lambda cfg, _: exercise(cfg, redis, cli, root))
