"""Archive a net LTV curve and its matching refund audit before publishing."""
from contextlib import closing
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main
from verify_cumulative_net import SQL as CURVE
from verify_net import create_tables
from verify_refund_time import AUDIT, LATE

REPORT = "2026-12-01:D0-D2"
PARAMS = dict(cohort_day="2026-12-01", as_of_utc=LATE, last_day=2)
RULE = "cumulative-net/refund-conflicts-v1"


def require(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def plain(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="milliseconds")
    raise TypeError(f"unsupported report type {type(value)!r}")


def capture(conn, *, after_curve=lambda: None):
    execute(conn, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    execute(conn, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        base = execute(conn, "SELECT ver FROM ltv_head WHERE report=%s", (REPORT,))[0][0]
        curve = execute(conn, CURVE, PARAMS)
        after_curve()
        audit = execute(conn, AUDIT, PARAMS)
        require(tuple(row[0] for row in curve), (0, 1, 2))
        # Immutable result evidence, not a backup of all inputs. Decimals are encoded as text.
        payload = json.dumps(dict(rule=RULE, params=PARAMS, curve=curve, audit=audit),
                             default=plain, sort_keys=True, separators=(",", ":"))
        return base, payload
    finally:
        conn.rollback()


def publish(conn, release, candidate, *, after_insert=lambda: None):
    base, payload = candidate
    conn.begin()
    try:
        current = execute(conn, "SELECT ver FROM ltv_head WHERE report=%s FOR UPDATE", (REPORT,))[0][0]
        old = execute(conn, """SELECT parent_ver,payload FROM ltv_release
                               WHERE report=%s AND ver=%s FOR UPDATE""", (REPORT, release))
        if old:
            result = "REPLAY" if old == ((base, payload),) else "CONFLICT"
        elif current != base or release <= current:
            result = "STALE"
        else:
            execute(conn, "INSERT INTO ltv_release VALUES (%s,%s,%s,%s)",
                    (REPORT, release, base, payload))
            after_insert()
            execute(conn, "UPDATE ltv_head SET ver=%s WHERE report=%s", (release, REPORT))
            result = "PUBLISHED"
        conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise


def read(conn, release=None):
    if release is None:
        rows = execute(conn, """SELECT r.ver,r.payload FROM ltv_head h JOIN ltv_release r
            ON r.report=h.report AND r.ver=h.ver WHERE h.report=%s""", (REPORT,))
    else:
        rows = execute(conn, "SELECT ver,payload FROM ltv_release WHERE report=%s AND ver=%s",
                       (REPORT, release))
    return [(ver, json.loads(payload)) for ver, payload in rows]


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as reader:
        require(execute(reader, "SELECT VERSION()"), (("8.0.46",),))
        execute(reader, "CREATE DATABASE ltv_published")
        reader.select_db("ltv_published")
        with reader.cursor() as cur:
            create_tables(cur)
        execute(reader, "CREATE TABLE ltv_head (report VARCHAR(64) PRIMARY KEY,ver BIGINT NOT NULL) ENGINE=InnoDB")
        execute(reader, """CREATE TABLE ltv_release (report VARCHAR(64),ver BIGINT,parent_ver BIGINT NOT NULL,
            payload LONGTEXT NOT NULL CHECK(JSON_VALID(payload)),PRIMARY KEY(report,ver)) ENGINE=InnoDB""")
        execute(reader, "INSERT INTO ltv_head VALUES (%s,0)", (REPORT,))
        execute(reader, """INSERT INTO registrations VALUES
            (1,'2026-11-30 16:00:00'),(2,'2026-12-01 00:00:00')""")
        execute(reader, """INSERT INTO captured_purchase VALUES
            ('mall',7,1,'2026-12-01 01:00:00.001',100),
            ('draw',7,1,'2026-12-01 16:00:00.001',200),
            ('draw',9,1,'2026-12-02 16:00:00',500)""")
        execute(reader, """INSERT INTO confirmed_refund VALUES
            ('mall',1,7,'2026-12-01 01:00:00','2026-12-01 03:00:00',1)""")
        execute(reader, """INSERT INTO coverage VALUES ('2026-12-01','mall'),('2026-12-01','draw'),
            ('2026-12-02','mall'),('2026-12-02','draw'),('2026-12-03','mall'),('2026-12-03','draw')""")
        execute(reader, "INSERT INTO refund_seal VALUES (%s,'mall'),(%s,'draw')", (LATE,LATE))

        cfg = dict(cfg, database="ltv_published")
        with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as obs:
            def correction():
                execute(writer, """UPDATE confirmed_refund SET confirmed_utc='2026-12-01 01:00:00.001'
                                   WHERE stream='mall' AND refund_id=1""")

            old = capture(reader, after_curve=correction)
            # The source correction committed between the two reads. Version 1 still has both old outputs.
            require(publish(writer, 1, old), "PUBLISHED")
            _, v1 = read(obs)[0]
            require(v1["curve"], [[0,2,"100","CHECK_REFUND",None,None],
                                  [1,2,"300","CHECK_REFUND",None,None],
                                  [2,2,"800","CHECK_REFUND",None,None]])
            require([row[:3] for row in v1["audit"]], [["mall",7,1]])
            print("v1: D0–D2 CHECK_REFUND, gross=100/300/800; one old refund audit row")
            corrected = capture(reader)
            require(corrected[0], 1)

            def abort():
                require(read(obs), [(1,v1)])
                require(read(obs, 2), [])
                raise RuntimeError("before head update")

            try:
                publish(writer, 2, corrected, after_insert=abort)
            except RuntimeError as exc:
                require(str(exc), "before head update")
            else:
                raise AssertionError("rollback not exercised")
            require(read(obs, 2), [])
            require(read(obs), [(1,v1)])
            require(publish(writer, 2, corrected), "PUBLISHED")
            ver, v2 = read(obs)[0]
            require(ver, 2)
            require(v2["params"], v1["params"])
            require(v2["audit"], [])
            require(v2["curve"], [[0,2,"100","READY","99","49.50"],
                                  [1,2,"300","READY","299","149.50"],
                                  [2,2,"800","READY","799","399.50"]])
            require(publish(writer, 1, old), "REPLAY")
            require(publish(writer, 1, corrected), "CONFLICT")
            require(publish(writer, 3, corrected), "STALE")
            require(read(obs), [(2,v2)])
            require(read(obs, 1), [(1,v1)])
            print("v2: same cutoff, net=99/299/799; v1 pinned and unchanged; rollback/replay/stale publish passed")
            print("MySQL 8.0.46")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
