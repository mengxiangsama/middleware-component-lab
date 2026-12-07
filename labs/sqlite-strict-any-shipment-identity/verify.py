"""Compare storage classes for textual shipment IDs in real SQLite tables."""
from contextlib import closing
import sqlite3


def insert_text_id(db, value):
    if type(value) is not str or not value.isascii() or not value.isdigit():
        raise ValueError("tracking ID must be ASCII digits as text")
    db.execute("INSERT INTO shipment(tracking) VALUES (?)", (value,))


with closing(sqlite3.connect(":memory:")) as conn:
    conn.executescript("""
        CREATE TABLE loose(tracking ANY PRIMARY KEY NOT NULL);
        CREATE TABLE typed(tracking ANY PRIMARY KEY NOT NULL) STRICT;
        CREATE TABLE shipment(tracking TEXT PRIMARY KEY NOT NULL) STRICT;
    """)
    conn.execute("INSERT INTO loose VALUES (?)", ("000042",))
    assert conn.execute("SELECT tracking,typeof(tracking) FROM loose").fetchall() == [(42, "integer")]
    assert conn.execute("INSERT OR IGNORE INTO loose VALUES (?)", ("42",)).rowcount == 0

    for key in ("000042", "42", 42):
        conn.execute("INSERT INTO typed VALUES (?)", (key,))
    assert conn.execute("SELECT tracking,typeof(tracking) FROM typed ORDER BY tracking").fetchall() == [
        (42, "integer"), ("000042", "text"), ("42", "text")]

    # STRICT TEXT alone still allows lossless conversion of an integer parameter to text.
    conn.execute("INSERT INTO shipment VALUES (?)", (7,))
    assert conn.execute("SELECT tracking,typeof(tracking) FROM shipment").fetchone() == ("7", "text")
    conn.execute("DELETE FROM shipment")
    for key in ("000042", "42", "1234567890123456789"):
        insert_text_id(conn, key)
    try:
        insert_text_id(conn, 42)
    except ValueError:
        pass
    else:
        raise AssertionError("wrong parameter type accepted")
    assert conn.execute("SELECT tracking FROM shipment ORDER BY tracking").fetchall() == [
        ("000042",), ("1234567890123456789",), ("42",)]
    conn.commit()
    print(f"sqlite={sqlite3.sqlite_version} ordinary_any=42:integer numeric_alias_inserted=0")
    print("strict_any=000042:text,42:text,42:integer strict_text_integer_coerced=7:text")
    print("protocol_guard=NUMERIC_REJECTED accepted_ids=000042,1234567890123456789,42")
