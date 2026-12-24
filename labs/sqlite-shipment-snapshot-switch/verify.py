"""Switch only the report version pointer, never replace a live SQLite file."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory

ROWS_7 = (("000021", 120), ("000042", 80))
ROWS_8 = (("000021", 120), ("000088", 80))


def db_path(root, revision):
    if not isinstance(revision, int) or revision < 1:
        raise ValueError("invalid report revision")
    return root / f"report-{revision}.sqlite"


def point(root):
    return int((root / "current").read_text(encoding="ascii").strip())


def rows(db):
    return tuple(db.execute("SELECT waybill, cents FROM shipment ORDER BY waybill"))


def report_revision(db):
    ((revision,),) = db.execute("SELECT revision FROM meta")
    return revision


@contextmanager
def opened(root, revision):
    with closing(sqlite3.connect(db_path(root, revision).as_uri() + "?mode=ro", uri=True)) as db:
        if report_revision(db) != revision:
            raise ValueError("SQLite report revision differs from pointer")
        yield db


def publish(root, revision, expected):
    # A trusted single publisher with exclusive ownership of this report directory.
    if (root / "current").exists() and revision <= point(root):
        raise ValueError("publication must advance")
    with opened(root, revision) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or rows(db) != expected:
            raise ValueError("report disagrees with independent manifest")
    with NamedTemporaryFile(mode="w", dir=root, prefix=".pointer-", delete=False, encoding="ascii") as f:
        tmp = Path(f.name)
        try:
            f.write(f"{revision}\n")
            f.close()
            tmp.replace(root / "current")
        finally:
            tmp.unlink(missing_ok=True)


def seed(root, revision, contents):
    path = db_path(root, revision)
    # Exclusive create, then one writer, no pointer until validation. Never mutate after publication.
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("CREATE TABLE meta(revision INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO meta VALUES (?)", (revision,))
            db.execute("CREATE TABLE shipment(waybill TEXT PRIMARY KEY, cents INTEGER NOT NULL)")
            db.executemany("INSERT INTO shipment VALUES (?, ?)", contents)
    assert not any(path.with_name(path.name + suffix).exists()
                   for suffix in ("-wal", "-shm", "-journal"))


def current_report(root):
    # Resolve exactly once per request and retain that connection until done.
    return opened(root, point(root))


def verify(root):
    seed(root, 7, ROWS_7)
    seed(root, 8, ROWS_8)
    seed(root, 9, ROWS_7)
    publish(root, 7, ROWS_7)
    with current_report(root) as ongoing:
        assert rows(ongoing) == ROWS_7
        publish(root, 8, ROWS_8)
        # Reusing the old connection would label V7 data with V8.
        assert (point(root), report_revision(ongoing), rows(ongoing)) == (8, 7, ROWS_7)
        with current_report(root) as new:
            assert (report_revision(new), rows(new)) == (8, ROWS_8)
    for revision, expected in ((9, ROWS_8), (7, ROWS_7)):
        try:
            publish(root, revision, expected)
        except ValueError:
            assert point(root) == 8
        else:
            raise AssertionError("bad publish accepted")
    with current_report(root) as committed:
        assert (report_revision(committed), rows(committed)) == (8, ROWS_8)
    print(f"SQLite {sqlite3.sqlite_version}: old request 7/000021+000042; new request 8/000021+000088; "
          "both 200 cents; equal-count wrong report and old publish rejected")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="shipment-switch-") as directory:
        verify(Path(directory))
