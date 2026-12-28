"""Replace a whole day from an approved immutable Parquet file list, one writer."""
from datetime import date
from pathlib import Path


def publish(db, day, revision, files, expected_rows, expected_cents):
    """A dedicated idle DuckDB connection and an independently supplied export manifest."""
    paths = [str(Path(p).resolve(strict=True)) for p in files]
    if (type(day) is not date or type(revision) is not int or revision <= 0
            or type(expected_rows) is not int or expected_rows <= 0
            or type(expected_cents) is not int or expected_cents < 0
            or not paths or len(paths) != len(set(paths))
            or any(c in path for path in paths for c in "*?[]")):
        raise ValueError("invalid day manifest")
    db.execute("BEGIN TRANSACTION")
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS published(
            business_day DATE, revision BIGINT, order_id VARCHAR, channel VARCHAR, amount_cents BIGINT,
            PRIMARY KEY(business_day, order_id))""")
        for path in paths:
            fields = db.execute(
                "DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=false)", [path]
            ).fetchall()
            if [(f[0], f[1]) for f in fields] != [
                ("business_day", "DATE"), ("revision", "BIGINT"), ("order_id", "VARCHAR"),
                ("channel", "VARCHAR"), ("amount_cents", "BIGINT")
            ]:
                raise ValueError("wrong schema")
        db.execute("""CREATE TEMP TABLE incoming_orders AS
            SELECT * FROM read_parquet(?, hive_partitioning=false)""", [paths])
        stats = db.execute("""SELECT count(*), count(DISTINCT order_id), sum(amount_cents),
            count(*) FILTER (WHERE business_day IS DISTINCT FROM ? OR revision IS DISTINCT FROM ?
                OR amount_cents IS NULL OR amount_cents < 0 OR coalesce(trim(channel),'')=''
                OR coalesce(trim(order_id),'')='') FROM incoming_orders""", [day, revision]).fetchone()
        if stats != (expected_rows, expected_rows, expected_cents, 0):
            raise ValueError("incomplete or inconsistent snapshot")
        prior = db.execute("SELECT max(revision) FROM published WHERE business_day=?", [day]).fetchone()[0]
        if prior is not None and prior > revision:
            raise ValueError("stale revision")
        if prior == revision:
            # Both sides have unique order IDs. Compare facts, not just totals.
            diff = db.execute("""SELECT count(*) FROM (
                (SELECT * FROM incoming_orders EXCEPT SELECT * FROM published WHERE business_day=?)
                UNION ALL
                (SELECT * FROM published WHERE business_day=? EXCEPT SELECT * FROM incoming_orders)
            )""", [day, day]).fetchone()[0]
            if diff:
                raise ValueError("revision conflict")
            outcome = "replay"
        else:
            db.execute("DELETE FROM published WHERE business_day=?", [day])
            db.execute("INSERT INTO published SELECT * FROM incoming_orders")
            outcome = "published"
        db.execute("DROP TABLE incoming_orders")
        db.execute("COMMIT")
        return outcome
    except BaseException:
        db.execute("ROLLBACK")
        raise
