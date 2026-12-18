"""Single-source, one-SKU reservation requests, with durable business outcomes."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from typing import NamedTuple


STREAM, GROUP = "lab:stock:events", "reservation"
ACK = (Path(__file__).resolve().parents[1] / "redis-stream-owner-ack-guard/ack.lua").read_text()


class Ticket(NamedTuple):
    entry_id: str
    owner: str
    deliveries: int
    fields: tuple[str, ...]


def ticket(cmd, owner, entry, *, stream=STREAM, group=GROUP):
    entry_id, fields = entry
    rows = cmd("XPENDING", stream, group, entry_id, entry_id, "1")
    if not rows or rows[0][1] != owner:
        raise RuntimeError("delivery no longer owned")
    return Ticket(entry_id, owner, rows[0][3], tuple(fields))


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE stock (
                sku TEXT PRIMARY KEY NOT NULL,
                units INTEGER NOT NULL CHECK (units >= 0)
            );
            CREATE TABLE receipt (
                event_id TEXT PRIMARY KEY NOT NULL,
                sku TEXT NOT NULL REFERENCES stock(sku),
                units INTEGER NOT NULL CHECK (units > 0),
                result TEXT NOT NULL CHECK (result IN ('RESERVED', 'SHORT'))
            );
            CREATE TABLE conflict (
                event_id TEXT NOT NULL REFERENCES receipt(event_id),
                offered_sku TEXT NOT NULL,
                offered_units INTEGER NOT NULL,
                PRIMARY KEY (event_id, offered_sku, offered_units)
            );
        """)


def parse(fields):
    if len(fields) != 6 or set(fields[::2]) != {"event_id", "sku", "units"}:
        raise ValueError("expected three distinct fields")
    values = dict(zip(fields[::2], fields[1::2]))
    for name in ("event_id", "sku"):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", values[name]):
            raise ValueError("invalid identifier")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", values["units"]):
        raise ValueError("invalid quantity")
    return values["event_id"], values["sku"], int(values["units"])


def decide(db, event_id, sku, units):
    saved = db.execute("SELECT sku, units, result FROM receipt WHERE event_id=?", (event_id,)).fetchone()
    if saved:
        if saved[:2] == (sku, units):
            return saved[2]
        db.execute("""INSERT INTO conflict VALUES (?, ?, ?)
                      ON CONFLICT(event_id, offered_sku, offered_units) DO NOTHING""",
                   (event_id, sku, units))
        return "CONFLICT"

    changed = db.execute("UPDATE stock SET units=units-? WHERE sku=? AND units>=?",
                         (units, sku, units)).rowcount
    if not changed and db.execute("SELECT 1 FROM stock WHERE sku=?", (sku,)).fetchone() is None:
        raise LookupError("unknown SKU")
    result = "RESERVED" if changed else "SHORT"
    db.execute("INSERT INTO receipt VALUES (?, ?, ?, ?)", (event_id, sku, units, result))
    return result


def handle(cmd, path, item, *, before_commit=None, after_commit=None):
    """Both fresh and claimed deliveries use this path. Hooks are crash points for tests."""
    values = parse(item.fields)
    with closing(sqlite3.connect(path, isolation_level=None, timeout=.2)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            result = decide(db, *values)
            if before_commit:
                before_commit()
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    if after_commit:
        after_commit()
    # A takeover can occur even after a successful business commit.
    acked = cmd("EVAL", ACK, "1", STREAM, GROUP, item.entry_id, item.owner, str(item.deliveries))
    return result, acked
