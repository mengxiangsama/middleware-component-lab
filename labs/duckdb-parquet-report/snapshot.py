"""Replace a whole day from an approved immutable Parquet file list, one writer."""
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class EmptyApproval:
    """Supplied only by the trusted upstream close process, never derived from file counts."""
    day: date
    revision: int


def publish(db, day, revision, files, expected_rows, expected_cents, *, empty_approval=None):
    """A dedicated idle DuckDB connection and an independently supplied export manifest."""
    paths = [str(Path(p).resolve(strict=True)) for p in files]
    if (type(day) is not date or type(revision) is not int or revision <= 0
            or type(expected_rows) is not int or expected_rows < 0
            or type(expected_cents) is not int or expected_cents < 0
            or not paths or len(paths) != len(set(paths))
            or any(c in path for path in paths for c in "*?[]")):
        raise ValueError("invalid day manifest")
    if expected_rows == 0:
        if (expected_cents != 0 or not isinstance(empty_approval, EmptyApproval)
                or type(empty_approval.revision) is not int or empty_approval != EmptyApproval(day, revision)):
            raise ValueError("missing or inconsistent zero-order approval")
    elif empty_approval is not None:
        raise ValueError("unexpected zero-order approval")
    db.execute("BEGIN TRANSACTION")
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS published(
            business_day DATE, revision BIGINT, order_id VARCHAR, channel VARCHAR, amount_cents BIGINT,
            PRIMARY KEY(business_day, order_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS order_day_head(
            business_day DATE PRIMARY KEY, revision BIGINT NOT NULL, order_count BIGINT NOT NULL,
            cents HUGEINT NOT NULL)""")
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
        stats = db.execute("""SELECT count(*), count(DISTINCT order_id), coalesce(sum(amount_cents), 0),
            count(*) FILTER (WHERE business_day IS DISTINCT FROM ? OR revision IS DISTINCT FROM ?
                OR amount_cents IS NULL OR amount_cents < 0 OR coalesce(trim(channel),'')=''
                OR coalesce(trim(order_id),'')='') FROM incoming_orders""", [day, revision]).fetchone()
        if stats != (expected_rows, expected_rows, expected_cents, 0):
            raise ValueError("incomplete or inconsistent snapshot")
        head = db.execute("SELECT revision, order_count, cents FROM order_day_head WHERE business_day=?",
                          [day]).fetchone()
        current = db.execute("""SELECT count(*), coalesce(sum(amount_cents), 0),
            count(*) FILTER (WHERE revision IS DISTINCT FROM ?) FROM published WHERE business_day=?""",
                             [head[0] if head else None, day]).fetchone()
        if current != ((head[1], head[2], 0) if head else (0, 0, 0)):
            raise ValueError("published rows and head disagree")
        prior = head[0] if head else None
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
            db.execute("INSERT OR REPLACE INTO order_day_head VALUES (?, ?, ?, ?)",
                       [day, revision, expected_rows, expected_cents])
            outcome = "published"
        db.execute("DROP TABLE incoming_orders")
        db.execute("COMMIT")
        return outcome
    except BaseException:
        db.execute("ROLLBACK")
        raise
