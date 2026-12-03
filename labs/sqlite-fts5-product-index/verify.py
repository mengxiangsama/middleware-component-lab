import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


INDEX_SQL = Path(__file__).with_name("index.sql")


def search(database, term):
    rows = database.execute(
        "SELECT rowid FROM product_search WHERE product_search MATCH ? ORDER BY rowid",
        (term,),
    )
    return [row[0] for row in rows]


def verify_database(path):
    with closing(sqlite3.connect(path)) as writer:
        writer.executescript(
            """
            CREATE TABLE products (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
            INSERT INTO products VALUES (101, 'USB C charger');
            """
        )
        writer.executescript(INDEX_SQL.read_text())

        assert search(writer, "charger") == []
        writer.execute("INSERT INTO product_search(product_search) VALUES ('rebuild')")
        writer.commit()
        assert search(writer, "charger") == [101]

        writer.execute("INSERT INTO products VALUES (102, 'desk lamp')")
        writer.commit()
        assert search(writer, "lamp") == [102]

        with closing(sqlite3.connect(path)) as reader:
            writer.execute("UPDATE products SET title = 'compact adapter' WHERE id = 101")
            assert search(writer, "adapter") == [101]
            assert search(writer, "charger") == []
            assert search(reader, "charger") == [101]
            assert search(reader, "adapter") == []
            writer.rollback()
            assert search(writer, "charger") == [101]
            assert search(writer, "adapter") == []

        writer.execute("UPDATE products SET title = 'compact adapter' WHERE id = 101")
        writer.execute("DELETE FROM products WHERE id = 102")
        writer.commit()

    with closing(sqlite3.connect(path)) as reader:
        assert search(reader, "adapter") == [101]
        assert search(reader, "charger") == []
        assert search(reader, "lamp") == []
        reader.execute("INSERT INTO product_search(product_search, rank) VALUES ('integrity-check', 1)")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="sqlite-product-search-") as directory:
        verify_database(Path(directory) / "products.sqlite")
    print(f"SQLite {sqlite3.sqlite_version}: existing charger indexed only after rebuild")
    print("Uncommitted rename visible to writer only; rollback restored charger")
    print("After committing rename and delete: adapter=[101], charger=[], lamp=[]; integrity-check passed")
