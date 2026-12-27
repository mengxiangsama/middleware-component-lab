import sqlite3
from typing import Optional
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import tempfile

SKU = "000042"


def data_version(db):
    with closing(db.execute("PRAGMA main.data_version")) as cursor:
        return cursor.fetchone()[0]


def read_units(db):
    with closing(db.execute("SELECT units FROM stock WHERE sku = ? LIMIT 2", (SKU,))) as cursor:
        rows = cursor.fetchall()
    if not rows:
        return None
    if len(rows) != 1 or type(rows[0][0]) is not int:
        raise ValueError("expected one integer balance for this SKU")
    return rows[0][0]


def set_units(db, n):
    db.execute("UPDATE stock SET units = ? WHERE sku = ?", (n, SKU))


@dataclass(frozen=True)
class Cache:
    token: int
    units: Optional[int]


def refresh(db, cache=None, force=False):
    # Only compare tokens made on this exact connection, and do not pin an open snapshot.
    if db.in_transaction:
        raise RuntimeError("cached reader should be in autocommit")
    watched = data_version(db)
    if cache is not None and not force and cache.token == watched:
        return cache
    # A commit after reading watched may cause an extra refresh; it cannot stamp stale data as new.
    return Cache(watched, read_units(db))


def main():
    print(f"SQLite {sqlite3.sqlite_version}")
    with tempfile.TemporaryDirectory(prefix="inventory-data-version-") as area:
        path = Path(area) / "store.db"
        with closing(sqlite3.connect(path, isolation_level=None)) as reader, closing(
            sqlite3.connect(path, isolation_level=None)
        ) as writer:
            assert reader.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            reader.execute("CREATE TABLE stock (sku TEXT PRIMARY KEY, units INTEGER NOT NULL)")
            reader.execute("INSERT INTO stock VALUES (?, 4)", (SKU,))
            cache = refresh(reader)

            set_units(reader, 5)
            assert refresh(reader, cache) is cache and cache.units == 4 and read_units(reader) == 5
            forced = refresh(reader, cache, force=True)
            assert forced.token == cache.token and forced.units == 5
            print("own commit: token unchanged, explicitly refresh 4 -> 5")

            writer.execute("BEGIN IMMEDIATE")
            set_units(writer, 6)
            assert refresh(reader, forced) is forced and read_units(reader) == 5
            writer.execute("ROLLBACK")
            assert refresh(reader, forced) is forced and read_units(reader) == 5
            print("writer rollback: token and quantity unchanged")

            set_units(writer, 8)
            start = refresh(reader, forced)
            assert start.token != forced.token and start.units == 8
            print("other connection committed: token changed, reload to 8")

            sampled = read_units(reader)
            set_units(writer, 9)  # Intentionally interleave before collecting the wrong cache token.
            late = Cache(data_version(reader), sampled)
            assert refresh(reader, late) is late and late.units == 8 and read_units(reader) == 9
            correct = refresh(reader, start)
            assert correct.units == 9 and correct.token == late.token
            print("bad read-then-token: stalls at 8; version-before-data reloads 9")

            reader.execute("BEGIN")
            try:
                refresh(reader, correct)
            except RuntimeError:
                pass
            else:
                raise AssertionError("must not reuse the watched cache inside a read transaction")
            finally:
                reader.execute("ROLLBACK")
        with closing(sqlite3.connect(path, isolation_level=None)) as reopened:
            assert refresh(reopened).units == 9
    print("PASS")


if __name__ == "__main__":
    main()
