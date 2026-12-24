"""Match the search box semantics when capturing a small catalog export."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3

from product_titles import import_titles, search_titles, CHECK
from search_export import capture_titles, ExportTooLarge
from verify_export import connect, HERE


def require(condition):
    if not condition:
        raise AssertionError("unexpected export result")


def ids(rows):
    return [key for key, _ in rows]


def verify(path):
    with connect(path) as db, connect(path) as reader:
        db.execute("CREATE TABLE products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        db.executescript((HERE / "index.sql").read_text())
        import_titles(db, [(1, "C# guide"), (2, "C guide"), (3, "c++ guide"),
                           (4, "C++ guide"), (5, "C++ 100%_"), (6, "轻便充电器")])
        db.execute(CHECK)
        phrase = capture_titles(reader, "C++", 5)
        require(ids(phrase) == [1, 2, 3, 4, 5])
        frozen = capture_titles(reader, "C++", 2, substring=True)
        for term, expected in [("C++", [4, 5]), ("充电器", [6]), ("%_", [5]), (" C++", [])]:
            batch = capture_titles(reader, term, 2, substring=True)
            require(ids(batch) == expected)
            require(batch == tuple(search_titles(reader, term, substring=True)))
        require(capture_titles(reader, "充电器", 2) == ())
        print("C++ phrase", ids(phrase), "literal", ids(frozen), "充电器 phrase [] literal [6]")
        for options, error in [({"max_rows": 1, "substring": True}, ExportTooLarge),
                               ({"max_rows": 2, "substring": "false"}, ValueError)]:
            try:
                capture_titles(reader, "C++", **options)
            except error:
                require(not reader.in_transaction)
            else:
                raise AssertionError("invalid request returned rows")
        require(capture_titles(reader, "C++", 2, substring=True) == frozen)
        import_titles(db, [(1, "C++ new"), (4, "C guide")])
        fresh = capture_titles(reader, "C++", 2, substring=True)
        require(frozen == ((4, "C++ guide"), (5, "C++ 100%_")))
        require(fresh == ((1, "C++ new"), (5, "C++ 100%_")))
        db.execute(CHECK)
        print("cap=1 rejected, retry", ids(frozen), "after rename", ids(fresh))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="literal-export-") as tmp:
        verify(Path(tmp) / "products.db")
    require(not Path(tmp).exists())
    print("SQLite", sqlite3.sqlite_version, "temporary database removed")
