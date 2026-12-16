import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from product_titles import import_titles, search_titles, CHECK
from search_export import capture_titles, ExportTooLarge

HERE = Path(__file__).resolve().parent
OLD = ((101, "usb cable"), (102, "blue cable"), (103, "long cable"))
NEW = ((100, "short cable"), (101, "usb cable"), (103, "long cable"), (104, "red cable"))


def connect(path):
    return closing(sqlite3.connect(path, isolation_level=None, timeout=0))


def verify(path):
    wal = Path(str(path) + "-wal")
    with connect(path) as writer, connect(path) as reader, connect(path) as maint:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        writer.executescript((HERE / "index.sql").read_text())
        import_titles(writer, OLD)
        assert maint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)

        try:
            capture_titles(reader, "cable", 2)
        except ExportTooLarge:
            assert not reader.in_transaction
        else:
            raise AssertionError("over-cap export should not produce partial output")
        assert capture_titles(reader, "notfound", 3) == ()
        frozen = capture_titles(reader, "cable", 3)
        assert frozen == OLD and not reader.in_transaction
        print("capture: 101/102/103; cap 2 rejects instead of emitting a partial export")

        # Negative control: a query transaction owned by a slow exporter.
        reader.execute("BEGIN")
        assert tuple(search_titles(reader, "cable")) == OLD
        live_page_one = frozen[:1]
        import_titles(writer, [(100, "short cable"), (102, "blue lamp"), (104, "red cable")])
        assert tuple(search_titles(reader, "cable")) == OLD
        assert tuple(search_titles(writer, "cable")) == NEW
        live_remaining = tuple(writer.execute(
            "SELECT rowid,title FROM product_search WHERE product_search MATCH ? "
            "AND rowid>? ORDER BY rowid", ('"cable"', live_page_one[-1][0]),
        ))
        assert tuple(row[0] for row in live_page_one + live_remaining) == (101, 103, 104)
        checkpoint = maint.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        assert checkpoint[0] == 0 and checkpoint[1] > checkpoint[2]
        assert maint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 1
        assert wal.stat().st_size > 0
        reader.execute("ROLLBACK")
        print("live cursor: 101/103/104; long-reader control blocks full checkpoint", checkpoint)

        assert maint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        assert wal.stat().st_size == 0
        pages = (frozen[0:1], frozen[1:2], frozen[2:])
        assert tuple(row for page in pages for row in page) == OLD
        assert frozen == OLD and capture_titles(reader, "cable", 4) == NEW
        assert search_titles(reader, "lamp") == [(102, "blue lamp")]
        writer.execute(CHECK)
        print("WAL reclaimed before sending frozen titles; new search=100/101/103/104; lamp=102")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="title-export-") as tmp:
        verify(Path(tmp) / "catalog.db")
    assert not Path(tmp).exists()
    print("SQLite", sqlite3.sqlite_version, "temporary DB/WAL removed")
