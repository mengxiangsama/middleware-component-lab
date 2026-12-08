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
from pymysqlreplication.event import XidEvent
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


def stream(settings, cursor, replica_id):
    with closing(pymysql.connect(**settings)) as verifier, verifier.cursor() as cur:
        cur.execute("SELECT @@server_uuid")
        if cur.fetchone()[0] != cursor.source:
            raise ValueError("checkpoint belongs to a different source")
    return BinLogStreamReader(connection_settings=dict(settings), server_id=replica_id,
                              resume_stream=True, blocking=False, log_file=cursor.file,
                              log_pos=cursor.offset, only_schemas=[DB],
                              only_tables=["shipment_outbox"],
                              only_events=[WriteRowsEvent, XidEvent])


def rows_from(event):
    names = ("event_id", "shipment_id", "line_id", "units")
    return tuple(tuple(row["values"][key] for key in names) for row in event.rows)


def collect(settings, start, replica_id, *, drop_mid_transaction=False):
    reader = stream(settings, start, replica_id)
    buffer, commits = [], []
    try:
        for event in reader:
            if isinstance(event, WriteRowsEvent):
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


def persist(conn, expected, after, facts, *, inject=False):
    # Checkpoint and projection always share this transaction, not just a callback.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        current = checkpoint(conn)
        if current != expected:
            return False
        if expected.source != after.source or expected.file != after.file or expected.offset >= after.offset:
            raise ValueError("fixture supports monotonic checkpoints on one source and log file")
        for event_id, shipment, line, units in facts:
            old = conn.execute("SELECT shipment_id,line_id,units FROM inbox WHERE event_id=?",
                               (event_id,)).fetchone()
            if old is None:
                conn.execute("INSERT INTO inbox VALUES (?,?,?,?)", (event_id, shipment, line, units))
            elif old != (shipment, line, units):
                raise ValueError("same event ID with different business payload")
            if inject:
                raise InterruptedBatch("after first target row, before checkpoint")
        conn.execute("UPDATE progress SET pos=? WHERE singleton=1", (after.offset,))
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

    # Persist real file positions, but deliberately run only one source and log file in this test.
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


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
