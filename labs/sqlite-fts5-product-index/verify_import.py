"""Run the old-title incident, repair and controls on isolated on-disk databases."""
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from product_titles import CHECK, import_titles, rebuild_index, search_titles


OLD = (101, "USB charger")
RENAMED = (101, "compact adapter")
LATEST = (101, "bright lamp")
CONTROL = (102, "desk charger")
REPLACE = "INSERT OR REPLACE INTO products(id, title) VALUES (?, ?)"


def connect(path):
    return closing(sqlite3.connect(path, isolation_level=None, timeout=0))


@contextmanager
def expect_sql_error(name):
    try:
        yield
    except sqlite3.DatabaseError as exc:
        if exc.sqlite_errorname != name:
            raise
    else:
        raise AssertionError(f"expected {name}")


def prepare(path):
    with connect(path) as db:
        mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()
        assert mode == ("delete",)
        db.execute("CREATE TABLE products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        db.executemany("INSERT INTO products VALUES (?, ?)", [OLD, CONTROL])
        db.executescript(Path(__file__).with_name("index.sql").read_text(encoding="utf-8"))
        rebuild_index(db)
        assert search_titles(db, "charger") == [OLD, CONTROL]


def replace_title(path, recursive):
    with connect(path) as db:
        db.execute("PRAGMA recursive_triggers=" + ("ON" if recursive else "OFF"))
        assert db.execute("PRAGMA recursive_triggers").fetchone() == (int(recursive),)
        db.execute(REPLACE, RENAMED)


def check_drift(path, current):
    with connect(path) as db:
        assert db.execute("SELECT * FROM products ORDER BY id").fetchall() == [current, CONTROL]
        assert search_titles(db, "charger") == [current, CONTROL]
        assert search_titles(db, current[1]) == [current]
        assert search_titles(db, "charger", substring=True) == [CONTROL]
        db.execute("INSERT INTO product_search(product_search) VALUES ('integrity-check')")
        with expect_sql_error("SQLITE_CORRUPT_VTAB"):
            db.execute(CHECK)


def verify_incident(path):
    prepare(path)
    replace_title(path, False)
    check_drift(path, RENAMED)
    print("PASS REPLACE OFF: charger=[101, 102] with 101='compact adapter', plain check OK, rank=1 SQLITE_CORRUPT_VTAB")

    with connect(path) as db:
        import_titles(db, [LATEST])
        assert search_titles(db, "adapter") == []
        assert search_titles(db, "lamp") == [LATEST]
    check_drift(path, LATEST)
    print("PASS switch only: adapter=[], lamp=[101], stale charger still matches 101")

    with connect(path) as writer, connect(path) as repair:
        writer.execute("BEGIN IMMEDIATE")
        with expect_sql_error("SQLITE_BUSY"):
            rebuild_index(repair)
        assert writer.in_transaction and not repair.in_transaction
        writer.execute("ROLLBACK")

    # Force a real COMMIT conflict in rollback-journal mode. No sleeps or fake error.
    with connect(path) as reader, connect(path) as repair:
        reader.execute("BEGIN")
        assert search_titles(reader, "charger") == [LATEST, CONTROL]
        trace = []
        repair.set_trace_callback(trace.append)
        with expect_sql_error("SQLITE_BUSY"):
            rebuild_index(repair)
        assert not repair.in_transaction
        assert [sql for sql in trace if sql in ("COMMIT", "ROLLBACK")] == ["COMMIT", "ROLLBACK"]
        reader.execute("ROLLBACK")
    check_drift(path, LATEST)
    print("PASS busy repair: BEGIN and COMMIT each hit SQLITE_BUSY, rolled back, mismatch confirmed after reopen")

    with connect(path) as db:
        rebuild_index(db)
    with connect(path) as db:
        assert db.execute("SELECT * FROM products ORDER BY id").fetchall() == [LATEST, CONTROL]
        assert search_titles(db, "charger") == [CONTROL]
        assert search_titles(db, "lamp") == [LATEST]
        assert search_titles(db, "adapter") == []
        db.execute(CHECK)
    print("PASS retry: charger=[102], lamp=[101], adapter=[], source unchanged, rank=1 OK")


def verify_prevention(path):
    prepare(path)
    with connect(path) as db:
        db.execute("PRAGMA recursive_triggers=OFF")
        assert db.execute("PRAGMA recursive_triggers").fetchone() == (0,)
        try:
            import_titles(db, [RENAMED, (None, "unknown")])
        except ValueError as exc:
            assert "integer ID" in str(exc)
        else:
            raise AssertionError("missing ID accepted")
        assert not db.in_transaction
        assert search_titles(db, "charger") == [OLD, CONTROL]
        assert search_titles(db, "adapter") == []
        assert db.execute("SELECT * FROM products ORDER BY id").fetchall() == [OLD, CONTROL]
        db.execute(CHECK)
        batch = [RENAMED, (103, "轻便充电器")]
        import_titles(db, batch)
        changes = db.total_changes
        import_titles(db, batch)
        assert db.total_changes == changes
    with connect(path) as db:
        assert search_titles(db, "charger") == [CONTROL]
        assert search_titles(db, "adapter") == [RENAMED]
        assert search_titles(db, "charger OR adapter") == []
        assert search_titles(db, 'adapter" OR "charger') == []
        assert db.execute("SELECT count(*) FROM products").fetchone() == (3,)
        db.execute(CHECK)
        print("PASS clean UPSERT: invalid second row rolled back, batch replay wrote 0, charger=[102], adapter=[101]")
        assert search_titles(db, "轻便充电器") == [batch[1]]
        assert search_titles(db, "充电器") == []
        assert search_titles(db, "充电器", substring=True) == [batch[1]]
        print("PASS literal substring: 充电器 in 轻便充电器 -> instr=[103], default FTS5 phrase=[]")


def verify_recursive(path):
    prepare(path)
    replace_title(path, True)
    with connect(path) as db:
        assert search_titles(db, "charger") == [CONTROL]
        assert search_titles(db, "adapter") == [RENAMED]
        db.execute(CHECK)
    print("PASS REPLACE ON control: charger=[102], adapter=[101], rank=1 OK")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run Python without optimization to enable assertions")
    with TemporaryDirectory(prefix="sqlite-product-import-") as directory:
        root = Path(directory)
        verify_incident(root / "incident.db")
        verify_prevention(root / "clean.db")
        verify_recursive(root / "recursive.db")
