"""One bounded page per call. The caller owns the schedule and the sweep budget."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from psycopg.errors import LockNotAvailable
from psycopg.pq import TransactionStatus

HERE = Path(__file__).resolve().parent
PAGE = (HERE / "scan_page.sql").read_text()
CLOSE = (HERE / "close.sql").read_text()


@dataclass(frozen=True)
class Cursor:
    as_of: datetime
    after: tuple[datetime, str] | None = None


@dataclass(frozen=True)
class Batch:
    closed: tuple[str, ...]
    unchanged: tuple[str, ...]
    deferred: tuple[str, ...]
    resume: Cursor | None


def require_idle(con):
    if not con.autocommit or con.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("use a dedicated idle autocommit connection")


def close_one(con, order_id, as_of, lock_ms, *, close_sql=CLOSE):
    """Use a trusted statement returning a row only on a successful close."""
    require_idle(con)
    if as_of.utcoffset() is None:
        raise ValueError("aware cutoff required")
    if type(lock_ms) is not int or not 1 <= lock_ms <= 60_000:
        raise ValueError("positive lock timeout up to 60000 ms required")
    try:
        with con.transaction():
            con.execute("SELECT set_config('lock_timeout', %s, true)", (f"{lock_ms}ms",))
            released = con.execute(close_sql, {"order_id": order_id, "as_of": as_of}).fetchone()
    except LockNotAvailable:
        # SQLSTATE 55P03. The transaction context has already rolled back the order update.
        require_idle(con)
        return "deferred"
    return "closed" if released is not None else "unchanged"


def scan_page(con, cursor, *, page_size=100, lock_ms=100, close_sql=CLOSE):
    require_idle(con)
    if cursor.as_of.utcoffset() is None or type(page_size) is not int or not 1 <= page_size <= 1000:
        raise ValueError("aware cutoff and page size 1..1000 required")
    after_time, after_id = cursor.after if cursor.after is not None else (None, None)
    rows = con.execute(PAGE, dict(as_of=cursor.as_of, after_time=after_time,
                                  after_id=after_id, page_size=page_size)).fetchall()
    groups = {"closed": [], "unchanged": [], "deferred": []}
    for _, order_id in rows:
        result = close_one(con, order_id, cursor.as_of, lock_ms, close_sql=close_sql)
        groups[result].append(order_id)

    # Even an entirely deferred page must move forward. None ends only this pass.
    resume = Cursor(cursor.as_of, rows[-1]) if len(rows) == page_size else None
    return Batch(tuple(groups["closed"]), tuple(groups["unchanged"]),
                 tuple(groups["deferred"]), resume)
