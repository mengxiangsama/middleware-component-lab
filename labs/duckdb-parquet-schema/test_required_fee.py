"""Gate DuckDB freight totals on every Parquet member's own schema."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")
    print(f"{label}: {actual!r}")


def pack(db, path, source):
    # Fixture owns the directory. Do not interpolate untrusted query text.
    quoted = "'" + str(path).replace("'", "''") + "'"
    db.execute(f"COPY ({source}) TO {quoted} (FORMAT PARQUET)")


def aggregate(db, inputs):
    return db.execute("""
      SELECT COUNT(*), COUNT(*)-COUNT(fee_cents), COALESCE(SUM(fee_cents),0)
      FROM read_parquet(?, union_by_name=true)
    """, [inputs]).fetchone()


def publish(db, inputs):
    if not inputs or len(set(inputs)) != len(inputs):
        raise ValueError("invalid manifest")
    for path in inputs:
        columns = dict((row[0], row[1]) for row in db.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [path]).fetchall())
        for col, declared in (("tracking", "VARCHAR"), ("fee_cents", "BIGINT")):
            if columns.get(col) != declared:
                raise ValueError(f"{Path(path).name}: {col} must be {declared}")
    rows, missing, cents = aggregate(db, inputs)
    if missing:
        raise ValueError("null fee value")
    db.execute("BEGIN")
    try:
        db.execute("UPDATE published SET row_count=?, cents=?", [rows, cents])
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def rejected(db, inputs, reason, old):
    try:
        publish(db, inputs)
    except ValueError as error:
        equal("rejected candidate", str(error), reason)
    else:
        raise AssertionError("candidate should not publish")
    equal("old totals retained", db.execute("SELECT * FROM published").fetchone(), old)


with TemporaryDirectory(prefix="freight-parquet-") as root:
    with closing(duckdb.connect(str(Path(root) / "report.duckdb"))) as db:
        print(f"DuckDB {duckdb.__version__}")
        db.execute("CREATE TABLE published(row_count BIGINT, cents HUGEINT)")
        db.execute("INSERT INTO published VALUES (2,1400)")
        old = (2, 1400)
        east, wrong, empty_wrong, nullable, west, empty_valid = (
            str(Path(root) / (name + ".parquet"))
            for name in ("east","wrong","empty_wrong","nullable","west","empty_valid"))
        pack(db, east, "SELECT '0007' AS tracking, 1200::BIGINT AS fee_cents")
        pack(db, wrong, "SELECT '0008' AS tracking, 900::BIGINT AS amount")
        pack(db, empty_wrong, "SELECT '0008' AS tracking WHERE false")
        pack(db, nullable, "SELECT '0008' AS tracking, NULL::BIGINT AS fee_cents")
        pack(db, west, "SELECT 900::BIGINT AS fee_cents, '0008' AS tracking, 'CNY' AS currency")
        pack(db, empty_valid, "SELECT '0009' AS tracking, 0::BIGINT AS fee_cents WHERE false")
        equal("bad union: two shipments, one ignored fee, partial amount",
              aggregate(db, [east, wrong]), (2, 1, 1200))
        equal("row-level test cannot see missing schema in empty member",
              aggregate(db, [east, empty_wrong]), (1, 0, 1200))
        rejected(db, [east, wrong], "wrong.parquet: fee_cents must be BIGINT", old)
        rejected(db, [east, empty_wrong], "empty_wrong.parquet: fee_cents must be BIGINT", old)
        rejected(db, [east, nullable], "null fee value", old)
        publish(db, [east, west, empty_valid])
        equal("published: field order and extra metadata tolerated",
              db.execute("SELECT * FROM published").fetchone(), (2, 2100))
