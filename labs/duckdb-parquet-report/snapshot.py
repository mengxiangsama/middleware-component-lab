"""Replace a whole day from an approved immutable Parquet file list, one writer."""
from contextlib import contextmanager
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
    with _transaction(db):
        return _publish_day(db, day, revision, files, expected_rows, expected_cents,
                            empty_approval=empty_approval)


@contextmanager
def _transaction(db):
    db.execute("BEGIN TRANSACTION")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def _publish_day(db, day, revision, files, expected_rows, expected_cents, *, empty_approval=None):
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
    return outcome


@dataclass(frozen=True)
class DayExport:
    day: date
    revision: int
    files: tuple[Path, ...]
    rows: int
    cents: int
    approval: EmptyApproval | None = None


def move_order(db, order_id, source, target):
    """Correct only the date of one globally unique order between two published days."""
    return move_orders(db, source, target, [order_id], [])


def move_orders(db, source, target, forward, reverse):
    """Move exactly the listed orders between two days. Both lists come from approval."""
    if source.day == target.day or not all(isinstance(ids, (tuple, list)) for ids in (forward, reverse)):
        raise ValueError("invalid move")
    days = [source.day, target.day]
    plan = [(oid, a.day, a.revision, b.day, b.revision)
            for a, b, ids in ((source, target, forward), (target, source, reverse)) for oid in ids]
    keys = [row[0] for row in plan]
    if (not keys or any(not isinstance(k, str) or not k.strip() for k in keys)
            or len(keys) != len(set(keys))):
        raise ValueError("missing or duplicate order")
    with _transaction(db):
        db.execute("""CREATE TABLE IF NOT EXISTS order_moves(
            order_id VARCHAR, src DATE, src_rev BIGINT, dst DATE, dst_rev BIGINT,
            PRIMARY KEY(order_id, src, src_rev, dst, dst_rev))""")
        if db.execute("SELECT count(*) FROM order_day_head WHERE business_day IN (?, ?)",
                      days).fetchone()[0] != 2:
            raise ValueError("both days must be published")
        db.execute("CREATE TEMP TABLE planned AS SELECT * FROM order_moves WHERE false")
        db.executemany("INSERT INTO planned VALUES (?, ?, ?, ?, ?)", plan)

        def misplaced(column):
            return db.execute(f"""SELECT m.order_id FROM planned m
                LEFT JOIN published p ON p.order_id=m.order_id
                GROUP BY m.order_id, m.{column}
                HAVING count(p.order_id) <> 1 OR min(p.business_day) IS DISTINCT FROM m.{column}
                LIMIT 1""").fetchone()

        wrong_source = misplaced("src")
        db.execute("""CREATE TEMP TABLE expected_move AS
            SELECT coalesce(m.dst, p.business_day) AS business_day,
                   p.order_id, p.channel, p.amount_cents
            FROM published p LEFT JOIN planned m ON p.order_id=m.order_id
            WHERE p.business_day IN (?, ?)""", days)
        outcomes = [_publish_day(db, part.day, part.revision, part.files, part.rows, part.cents,
                                 empty_approval=part.approval) for part in (source, target)]
        if outcomes == ["replay", "replay"]:
            receipts = db.execute("""SELECT * FROM order_moves
                WHERE (src=? AND src_rev=? AND dst=? AND dst_rev=?)
                   OR (dst=? AND dst_rev=? AND src=? AND src_rev=?)""",
                [source.day, source.revision, target.day, target.revision] * 2).fetchall()
            if set(receipts) != set(plan):
                raise ValueError("move receipts differ from plan")
        elif outcomes == ["published", "published"] and not wrong_source:
            db.execute("INSERT INTO order_moves SELECT * FROM planned")
        else:
            raise ValueError("both revisions must advance from a unique source order")
        diff = db.execute("""WITH actual AS (
            SELECT business_day, order_id, channel, amount_cents
            FROM published WHERE business_day IN (?, ?))
            (SELECT * FROM actual EXCEPT ALL SELECT * FROM expected_move)
            UNION ALL
            (SELECT * FROM expected_move EXCEPT ALL SELECT * FROM actual)""", days).fetchone()
        if diff or misplaced("dst"):
            raise ValueError("unexpected order changes")
        db.execute("DROP TABLE planned")
        db.execute("DROP TABLE expected_move")
        return outcomes[0]
