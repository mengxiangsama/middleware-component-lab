"""MySQL commit-ordered card revisions into separate ClickHouse candidates."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys
from uuid import uuid4

import pymysql
from guard import event_id, fixed
from verify import execute, interrupt, main as with_mysql
from verify_server import main as with_clickhouse


def require(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def scalar(conn, sql):
    return execute(conn, sql)[0][0]


def source(conn, key, old, new, change, *, deleted=0, commit=True):
    # One sequence row per independently published stream. All writers use it.
    conn.begin()
    try:
        rev = scalar(conn, "SELECT head FROM clock WHERE id=1 FOR UPDATE") + 1
        execute(conn, "INSERT INTO revisions VALUES (%s,%s,%s,%s,%s,%s)",
                (rev, key, old, new, change, deleted))
        execute(conn, "UPDATE clock SET head=%s WHERE id=1", (rev,))
        conn.commit() if commit else conn.rollback()
        return rev
    except BaseException:
        conn.rollback()
        raise


def inspect(db, table):
    return tuple((int(rev), int(key), Decimal(old), Decimal(new), Decimal(change), int(deleted))
                 for rev, key, old, new, change, deleted in
                 (row.split("\t") for row in db.query(
                     f"SELECT * FROM {table} ORDER BY rev", "TSVRaw").splitlines()))


def stage(conn, db, base, lo, hi, page_size=1):
    table = "card_catchup_" + uuid4().hex
    db.query(f"""CREATE TABLE {table} (rev UInt64, event_id UInt32,
          old_price Decimal(12,4), new_price Decimal(12,4),
          amount Decimal(10,4), deleted UInt8) ENGINE=MergeTree ORDER BY rev""")
    previous = ()
    if base:
        previous = inspect(db, base)
        require(tuple(row[0] for row in previous), tuple(range(1, lo + 1)))
        db.query(f"INSERT INTO {table} SELECT * FROM {base}")
    cursor, delta = lo, []
    while cursor < hi:
        page = execute(conn, """SELECT * FROM revisions WHERE rev>%s AND rev<=%s
                               ORDER BY rev LIMIT %s""", (cursor, hi, page_size))
        if not page:
            raise AssertionError("missing revision page")
        for rev, key, old, new, change, deleted in page:
            require(rev, cursor + 1)
            data = (rev, event_id(key), fixed(old), fixed(new), fixed(change, change=True), deleted)
            db.query(f"""INSERT INTO {table} SELECT {{rev:UInt64}}, {{key:UInt32}},
                     toDecimal64({{old:String}},4), toDecimal64({{new:String}},4),
                     toDecimal64({{change:String}},4), {{deleted:UInt8}}""",
                     params=dict(zip(("rev", "key", "old", "new", "change", "deleted"), data)))
            cursor = rev
            delta.append(data)
    # Small-fixture reconciliation; an application can compare by bounded chunks.
    require(inspect(db, table), previous + tuple(delta))
    return table, tuple(row[0] for row in delta)


def publish(conn, candidate, hi, expected):
    # No ClickHouse I/O while holding the source lock. The checked table is immutable.
    conn.begin()
    try:
        head = scalar(conn, "SELECT head FROM clock WHERE id=1 FOR UPDATE")
        current = execute(conn, "SELECT ver, table_name FROM published WHERE id=1 FOR UPDATE")[0]
        if head != hi or current != expected:
            conn.rollback()
            return False
        execute(conn, "UPDATE published SET ver=%s, table_name=%s WHERE id=1", (hi, candidate))
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def current(db, table):
    result = db.query(f"""SELECT event_id, p.1, p.2, p.3 FROM
        (SELECT event_id, argMax(tuple(old_price,new_price,amount,deleted),rev) AS p
         FROM {table} GROUP BY event_id)
         WHERE p.4=0 ORDER BY event_id""", "TSVRaw")
    return [(int(key), Decimal(old), Decimal(new), Decimal(change))
            for key, old, new, change in (r.split("\t") for r in result.splitlines())]


def exercise(config, db):
    with closing(pymysql.connect(**config)) as reader, closing(pymysql.connect(**config)) as writer:
        require(scalar(reader, "SELECT VERSION()"), "8.0.46")
        execute(reader, "CREATE DATABASE card_online")
        for conn in (reader, writer):
            conn.select_db("card_online")
        execute(reader, "CREATE TABLE clock (id TINYINT PRIMARY KEY, head BIGINT NOT NULL) ENGINE=InnoDB")
        execute(reader, """CREATE TABLE revisions (
            rev BIGINT PRIMARY KEY, event_id INT UNSIGNED NOT NULL,
            old_price DECIMAL(13,5) NOT NULL, new_price DECIMAL(13,5) NOT NULL,
            amount DECIMAL(11,5) NOT NULL, deleted TINYINT NOT NULL CHECK(deleted IN (0,1))
            ) ENGINE=InnoDB""")
        execute(reader, """CREATE TABLE published (id TINYINT PRIMARY KEY,
                        ver BIGINT NOT NULL, table_name VARCHAR(80) NOT NULL) ENGINE=InnoDB""")
        execute(reader, "INSERT INTO clock VALUES (1,0)")
        execute(reader, "INSERT INTO published VALUES (1,0,'')")
        pointer = "SELECT ver, table_name FROM published WHERE id=1"
        head = "SELECT head FROM clock WHERE id=1"
        source(writer, 90, "12.3401", "12.3499", "0.0098")
        source(writer, 91, "9.8701", "9.8698", "-0.0003")
        base, revisions = stage(reader, db, None, 0, scalar(reader, head))
        require(revisions, (1, 2))
        require(publish(reader, base, 2, (0, "")), True)
        old_values = current(db, base)
        require(old_values, [
            (90, Decimal("12.3401"), Decimal("12.3499"), Decimal("0.0098")),
            (91, Decimal("9.8701"), Decimal("9.8698"), Decimal("-0.0003")),
        ])
        source(writer, 90, "12.3401", "12.3501", "0.0100")
        hi = scalar(reader, head)
        # The two connections really commit new source rows before the old draft is published.
        require(source(writer, 99, "0.0000", "0.0001", "0.0001", commit=False), 4)
        require(scalar(reader, head), 3)
        require(source(writer, 7, "1.0000", "1.0001", "0.0001"), 4)
        source(writer, 91, "0.0000", "0.0000", "0.0000", deleted=1)
        require(execute(reader, "SELECT event_id FROM revisions WHERE event_id>91"), ())
        draft, copied = stage(reader, db, base, 2, hi)
        require(copied, (3,))
        require(publish(reader, draft, hi, (2, base)), False)
        require(execute(reader, pointer), ((2, base),))
        require(current(db, base), old_values)
        print("Source advanced 3→5; candidate at 3 not published; old version still shows 90 and 91")
        hi = scalar(reader, head)
        ready, copied = stage(reader, db, base, 2, hi)
        require(copied, (3, 4, 5))
        require(current(db, ready), [
            (7, Decimal("1.0000"), Decimal("1.0001"), Decimal("0.0001")),
            (90, Decimal("12.3401"), Decimal("12.3501"), Decimal("0.0100")),
        ])
        require(publish(reader, ready, hi, (2, base)), True)
        require(publish(reader, ready, hi, (2, base)), False)
        require(publish(reader, draft, 3, (5, ready)), False)
        require(execute(reader, pointer), ((5, ready),))
        require(current(db, base), old_values)
        print("Published 5: late event 7 is present, event 90 delta=0.0100, event 91 withdrawn")
        print("Rolled-back event 99 absent; old table stable; ClickHouse", db.query("SELECT version()").strip())


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, ch22, work = (Path(x).resolve() for x in sys.argv[1:])
    with_mysql(server, base, lib, exercise=lambda cfg, _: with_clickhouse(
        ch22, work, exercise=lambda db: exercise(cfg, db)))
