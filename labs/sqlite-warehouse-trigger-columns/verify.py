#!/usr/bin/env python3
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

SCHEMA = """
CREATE TABLE stock(
  sku TEXT PRIMARY KEY, available INTEGER NOT NULL CHECK(available >= 0), note TEXT
);
CREATE TABLE stock_audit(sku TEXT NOT NULL, before_qty INTEGER, after_qty INTEGER);
INSERT INTO stock VALUES ('SKU-0042', 8, 'east');
"""

def install(con, columns):
    # SQL text only comes from the two fixed test migrations below.
    con.executescript(f"""
    BEGIN;
    DROP TRIGGER IF EXISTS audit_stock;
    CREATE TRIGGER audit_stock AFTER UPDATE{columns} ON stock
    WHEN OLD.available IS NOT NEW.available
    BEGIN
      INSERT INTO stock_audit VALUES (NEW.sku, OLD.available, NEW.available);
    END;
    COMMIT;
    """)

def state(path):
    with closing(sqlite3.connect(path)) as reader:
        return (
            reader.execute("SELECT available, note FROM stock").fetchone(),
            reader.execute("SELECT sku, before_qty, after_qty FROM stock_audit ORDER BY rowid").fetchall(),
        )

with TemporaryDirectory(prefix="sqlite-warehouse-trigger-") as directory:
    path = Path(directory) / "warehouse.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.executescript(SCHEMA)
        install(writer, " OF avaliable")
        with writer:
            writer.execute("UPDATE stock SET available=6 WHERE sku=?", ("SKU-0042",))
        bad = state(path)
        assert bad == ((6, "east"), []), bad

        install(writer, "")
        with writer:
            writer.execute("UPDATE stock SET note='zone-a' WHERE sku=?", ("SKU-0042",))
            writer.execute("UPDATE stock SET available=available WHERE sku=?", ("SKU-0042",))
        unchanged = state(path)
        assert unchanged == ((6, "zone-a"), []), unchanged

        with writer:
            writer.execute("UPDATE stock SET available=0 WHERE sku=?", ("SKU-0042",))
        good = state(path)
        assert good == ((0, "zone-a"), [("SKU-0042", 6, 0)]), good

        writer.execute("UPDATE stock SET available=2 WHERE sku=?", ("SKU-0042",))
        assert writer.execute("SELECT count(*) FROM stock_audit").fetchone() == (2,)
        writer.rollback()
        assert state(path) == good

print(f"SQLite {sqlite3.sqlite_version}; typo_commits_stock={bad[0][0]} audit=0; "
      f"note_and_same_value_audit={len(unchanged[1])}; valid_commits={good}; "
      "rollback_preserved=0/audit=1; temp_db_removed=" + str(not path.exists()))
