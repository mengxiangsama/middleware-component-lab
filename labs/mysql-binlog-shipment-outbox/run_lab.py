"""Read actual MySQL committed row binlog; project into an isolated SQLite file."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
import secrets
import signal
import sqlite3
import sys

import pymysql
from pymysqlreplication import BinLogStreamReader
from pymysqlreplication.event import RotateEvent, XidEvent
from pymysqlreplication.row_event import WriteRowsEvent
from verify import interrupt, main

SCHEMA = Path(__file__).resolve().parent / "schema.sql"
DB = "cdc_shipping_lab"


@dataclass(frozen=True)
class Cursor:
    source: str
    file: str
    offset: int


class InterruptedBatch(Exception):
    pass


def retained_logs(settings, source):
    with closing(pymysql.connect(**settings)) as verifier, verifier.cursor() as cur:
        cur.execute("SELECT @@server_uuid")
        if cur.fetchone()[0] != source:
            raise ValueError("checkpoint belongs to a different source")
        cur.execute("SHOW BINARY LOGS")
        return {row[0]: int(row[1]) for row in cur.fetchall()}


def stream(settings, cursor, replica_id):
    logs = retained_logs(settings, cursor.source)
    if cursor.file not in logs:
        raise ValueError("checkpoint log is not retained; recover from an independently verified baseline")
    if not 4 <= cursor.offset <= logs[cursor.file]:
        raise ValueError("checkpoint offset is outside the retained log")
    return BinLogStreamReader(connection_settings=dict(settings), server_id=replica_id,
                              resume_stream=True, blocking=False, log_file=cursor.file,
                              log_pos=cursor.offset, only_schemas=[DB],
                              only_tables=["shipment_outbox"],
                              only_events=[WriteRowsEvent, XidEvent, RotateEvent])


def rows_from(event):
    names = ("event_id", "shipment_id", "line_id", "units")
    return tuple(tuple(row["values"][key] for key in names) for row in event.rows)


def collect(settings, start, replica_id, *, drop_mid_transaction=False):
    reader = stream(settings, start, replica_id)
    buffer, commits = [], []
    try:
        for event in reader:
            if isinstance(event, RotateEvent):
                if buffer:
                    raise ValueError("binlog rotated with an incomplete business transaction")
            elif isinstance(event, WriteRowsEvent):
                fragment = rows_from(event)
                assert fragment
                buffer.extend(fragment)
                if drop_mid_transaction:
                    assert len(buffer) == 1, "fixture must emit two separate insert row events"
                    assert reader.log_pos > start.offset
                    return tuple(buffer)
            elif isinstance(event, XidEvent) and buffer:
                file = reader.log_file
                if isinstance(file, bytes):
                    file = file.decode("ascii")
                after = Cursor(start.source, file, reader.log_pos)
                commits.append((after, tuple(buffer)))
                buffer.clear()
        assert not buffer, "incomplete transaction: discard volatile state and reconnect"
        return tuple(commits)
    finally:
        reader.close()


def checkpoint(conn):
    return Cursor(*conn.execute("SELECT source,file,pos FROM progress WHERE singleton=1").fetchone())


def persist(conn, expected, after, facts, *, inject=False, logs=None):
    # Checkpoint and projection always share this transaction, not just a callback.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        current = checkpoint(conn)
        if current != expected:
            return False
        if expected.source != after.source or after.offset < 4:
            raise ValueError("invalid checkpoint transition")
        if expected.file == after.file:
            if expected.offset >= after.offset:
                raise ValueError("checkpoint offset may not regress in the same file")
        else:
            order = list(logs or ())
            if (expected.file not in order or after.file not in order
                    or order.index(expected.file) >= order.index(after.file)
                    or not expected.offset <= logs[expected.file] or not after.offset <= logs[after.file]):
                raise ValueError("checkpoint cannot move across unverified or reversed log files")
        for event_id, shipment, line, units in facts:
            old = conn.execute("SELECT shipment_id,line_id,units FROM inbox WHERE event_id=?",
                               (event_id,)).fetchone()
            if old is None:
                conn.execute("INSERT INTO inbox VALUES (?,?,?,?)", (event_id, shipment, line, units))
            elif old != (shipment, line, units):
                raise ValueError("same event ID with different business payload")
            if inject:
                raise InterruptedBatch("after first target row, before checkpoint")
        conn.execute("UPDATE progress SET file=?,pos=? WHERE singleton=1", (after.file, after.offset))
    return True


@contextmanager
def source_transaction(db):
    db.begin()
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def add(cur, event, shipment, line, units):
    cur.execute("INSERT INTO shipment_line VALUES (%s,%s,%s)", (shipment, line, units))
    cur.execute("INSERT INTO shipment_outbox VALUES (%s,%s,%s,%s)", (event, shipment, line, units))


def run(config, data):
    password = secrets.token_hex(18)
    with closing(pymysql.connect(**config)) as source, source.cursor() as cur:
        cur.execute("SELECT VERSION(),@@log_bin,@@server_id,@@binlog_format,@@binlog_row_image,@@server_uuid")
        mysql, enabled, server_id, fmt, image, source_id = cur.fetchone()
        assert mysql == "8.0.46" and enabled and server_id and fmt == "ROW" and image == "FULL"
        cur.execute("SET GLOBAL binlog_row_metadata='FULL'")
        cur.execute("SELECT @@binlog_row_metadata,@@binlog_transaction_compression")
        assert cur.fetchone() == ("FULL", 0)
        cur.execute(f"CREATE DATABASE {DB}")
        cur.execute(f"USE {DB}")
        for stmt in SCHEMA.read_text().split(";"):
            if stmt.strip():
                cur.execute(stmt)
        cur.execute("CREATE USER 'cdc_lab'@'localhost' IDENTIFIED BY %s REQUIRE SSL", (password,))
        cur.execute("GRANT REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO 'cdc_lab'@'localhost'")
        cur.execute(f"GRANT SELECT ON {DB}.* TO 'cdc_lab'@'localhost'")

        def source_cursor():
            cur.execute("SHOW MASTER STATUS")
            file, offset, *_ = cur.fetchone()
            return Cursor(source_id, file, offset)

        initial = source_cursor()
        with source_transaction(source):
            add(cur, "event-1", "000042", "01", 3)
            add(cur, "event-2", "000042", "02", 9)
        first = source_cursor()
        try:
            with source_transaction(source):
                add(cur, "rolled-back", "000042", "skip", 99)
                raise InterruptedBatch("source rollback")
        except InterruptedBatch:
            pass
        assert source_cursor() == first
        with source_transaction(source):
            add(cur, "event-3", "000042", "03", 5)
        last = source_cursor()

        cur.execute("SELECT COUNT(*),SUM(units) FROM shipment_line WHERE shipment_id='000042'")
        assert cur.fetchone() == (3, 17)

    settings = {**config, "user": "cdc_lab", "password": password}
    with closing(pymysql.connect(**settings)) as client, client.cursor() as cur:
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]

    wrong_source = Cursor("different-source", initial.file, initial.offset)
    try:
        collect(settings, wrong_source, 10)
    except ValueError as error:
        assert str(error) == "checkpoint belongs to a different source"
    else:
        raise AssertionError("a checkpoint from a different source was accepted")

    # First confirm the original failure boundaries within one source file.
    target = data.parent / "cdc-sink.db"
    with closing(sqlite3.connect(target)) as writer, closing(sqlite3.connect(target)) as observer:
        writer.executescript("""
            CREATE TABLE progress(singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                                  source TEXT NOT NULL,file TEXT NOT NULL,pos INTEGER NOT NULL);
            CREATE TABLE inbox(event_id TEXT PRIMARY KEY,shipment_id TEXT NOT NULL,
                               line_id TEXT NOT NULL,units INTEGER NOT NULL CHECK(units>0));
        """)
        with writer:
            writer.execute("INSERT INTO progress VALUES (1,?,?,?)", (initial.source, initial.file, initial.offset))
        assert collect(settings, initial, 11, drop_mid_transaction=True) == (("event-1", "000042", "01", 3),)
        assert checkpoint(observer) == initial and observer.execute("SELECT COUNT(*) FROM inbox").fetchone() == (0,)

        found = collect(settings, checkpoint(observer), 12)
        assert found == (
            (first, (("event-1", "000042", "01", 3), ("event-2", "000042", "02", 9))),
            (last, (("event-3", "000042", "03", 5),)),
        ), found
        try:
            persist(writer, initial, *found[0], inject=True)
        except InterruptedBatch:
            pass
        else:
            raise AssertionError("expected a rolled-back sink transaction")
        assert checkpoint(observer) == initial and observer.execute("SELECT COUNT(*) FROM inbox").fetchone() == (0,)

        resumed = collect(settings, checkpoint(observer), 13)
        assert resumed == found and persist(writer, initial, *resumed[0])
        assert checkpoint(observer) == first
        assert observer.execute("SELECT COUNT(*),SUM(units) FROM inbox").fetchone() == (2,12)
        again = collect(settings, checkpoint(observer), 14)
        assert again == (found[1],) and persist(writer, first, *again[0])
        assert checkpoint(observer) == last
        assert not persist(writer, initial, *found[0]), "stale reader moved checkpoint backward"
        assert observer.execute("SELECT COUNT(*),SUM(units) FROM inbox").fetchone() == (3,17)
        assert collect(settings, checkpoint(observer), 15) == ()
        print(f"MySQL {mysql} ROW/FULL, mysql-replication {version('mysql-replication')}, SQLite {sqlite3.sqlite_version}")
        print(f"PASS: source TX 2+1 rows; rolled-back 99 absent; after partial read, restart at {initial.offset}")
        print(f"PASS: target rollback leaves no rows and previous checkpoint; retry -> 12 then 17, offsets {first.offset}/{last.offset}")
        print("PASS: wrong source rejected; stale batch cannot regress checkpoint; final resume empty")
        rotation(config, settings, observer, writer, last)


def rotation(config, settings, observer, writer, start):
    def position(cur):
        cur.execute("SHOW MASTER STATUS")
        file, offset, *_ = cur.fetchone()
        return Cursor(start.source, file, offset)

    with closing(pymysql.connect(**config)) as source, source.cursor() as cur:
        cur.execute(f"USE {DB}")
        with source_transaction(source):
            add(cur, "event-4", "000042", "04", 4)
        old_end = position(cur)
        assert old_end.file == start.file and old_end.offset > start.offset
        cur.execute("FLUSH BINARY LOGS")
        new_begin = position(cur)
        assert new_begin.file != old_end.file
        with source_transaction(source):
            add(cur, "event-5", "000042", "05", 6)
        new_end = position(cur)
        assert new_end.file == new_begin.file and new_end.offset < old_end.offset
        cur.execute("SELECT COUNT(*),SUM(units) FROM shipment_line WHERE shipment_id='000042'")
        assert cur.fetchone() == (5, 27)

    copied = collect(settings, start, 16)
    assert copied == (
        (old_end, (("event-4", "000042", "04", 4),)),
        (new_end, (("event-5", "000042", "05", 6),)),
    ), copied
    assert persist(writer, start, *copied[0])
    assert checkpoint(observer) == old_end
    logs = retained_logs(settings, start.source)
    assert list(logs).index(old_end.file) < list(logs).index(new_end.file)

    remaining = collect(settings, old_end, 17)
    assert remaining == copied[1:]
    try:
        persist(writer, old_end, *remaining[0], inject=True, logs=logs)
        raise AssertionError("target did not roll back across rotation")
    except InterruptedBatch:
        pass
    assert checkpoint(observer) == old_end
    assert observer.execute("SELECT COUNT(*),SUM(units) FROM inbox").fetchone() == (4, 21)

    retried = collect(settings, checkpoint(observer), 18)
    assert retried == remaining and persist(writer, old_end, *retried[0], logs=logs)
    assert checkpoint(observer) == new_end
    assert not persist(writer, old_end, *remaining[0], logs=logs)
    assert collect(settings, new_end, 19) == ()
    try:
        persist(writer, new_end, old_end, (), logs=logs)
        raise AssertionError("reverse cross-file update accepted")
    except ValueError as error:
        assert str(error) == "checkpoint cannot move across unverified or reversed log files"

    # Purge only the isolated source's pre-rotation file after the good target checkpoint.
    with closing(pymysql.connect(**config)) as source, source.cursor() as cur:
        cur.execute("PURGE BINARY LOGS TO %s", (new_end.file,))
    assert old_end.file not in retained_logs(settings, start.source)
    try:
        collect(settings, old_end, 20)
        raise AssertionError("purged cursor silently skipped to newer log")
    except ValueError as error:
        assert "checkpoint log is not retained" in str(error)
    assert checkpoint(observer) == new_end
    assert collect(settings, new_end, 21) == ()
    assert observer.execute("SELECT COUNT(*),SUM(units) FROM inbox").fetchone() == (5, 27)
    print(f"PASS: real rotation {old_end.file}:{old_end.offset} -> {new_end.file}:{new_end.offset}; "
          "sink rollback leaves 21 units, successful re-read gives 5 rows / 27")
    print("PASS: older/purged file rejected, no jump to newest or checkpoint rewrite")



if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
