"""One bounded page per call. The caller owns the schedule and the sweep budget."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import random
import time
from typing import Callable

from psycopg import DatabaseError
from psycopg.errors import DeadlockDetected, LockNotAvailable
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
    review: tuple[str, ...] = ()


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


@dataclass(frozen=True)
class DeadlockRetry:
    """Opt in only for a complete, replayable, database-only close transaction."""

    max_retries: int = 1
    observe: Callable[[str, str, int, bool], None] | None = None

    def __post_init__(self):
        if type(self.max_retries) is not int or not 1 <= self.max_retries <= 3:
            raise ValueError("choose 1..3 additional attempts or omit the policy")
        if self.observe is not None and not callable(self.observe):
            raise ValueError("expected a deadlock observer")


def _close_candidate(con, order_id, as_of, lock_ms, close_sql, policy):
    """Retry only a server-confirmed deadlock, preserving the candidate and cutoff."""
    failures = 0
    while True:
        try:
            return close_one(con, order_id, as_of, lock_ms, close_sql=close_sql)
        except DeadlockDetected as exc:
            if policy is None:
                raise
            # The entire transaction has exited. Never retry just the second SKU.
            require_idle(con)
            failures += 1
            again = failures <= policy.max_retries
            if policy.observe is not None:
                policy.observe(order_id, exc.sqlstate, failures, again)
            if not again:
                return "deferred"
        # No locks held by the failed attempt while waiting.
        time.sleep(random.uniform(0.010, 0.020) * 2 ** (failures - 1))


def scan_page(con, cursor, *, page_size=100, lock_ms=100, close_sql=CLOSE, deadlock_retry=None):
    if deadlock_retry is not None and not isinstance(deadlock_retry, DeadlockRetry):
        raise ValueError("expected DeadlockRetry or None")
    require_idle(con)
    if cursor.as_of.utcoffset() is None or type(page_size) is not int or not 1 <= page_size <= 1000:
        raise ValueError("aware cutoff and page size 1..1000 required")
    after_time, after_id = cursor.after if cursor.after is not None else (None, None)
    rows = con.execute(PAGE, dict(as_of=cursor.as_of, after_time=after_time,
                                  after_id=after_id, page_size=page_size)).fetchall()
    groups = {"closed": [], "unchanged": [], "deferred": [], "review": []}
    for _, order_id in rows:
        try:
            result = _close_candidate(con, order_id, cursor.as_of, lock_ms, close_sql, deadlock_retry)
        except DatabaseError as exc:
            # Reserved by receipt.sql. Never retry a business mismatch as a deadlock.
            if exc.sqlstate != "P7501":
                raise
            require_idle(con)
            result = "review"
        groups[result].append(order_id)

    # Even an entirely deferred page must move forward. None ends only this pass.
    resume = Cursor(cursor.as_of, rows[-1]) if len(rows) == page_size else None
    return Batch(tuple(groups["closed"]), tuple(groups["unchanged"]),
                 tuple(groups["deferred"]), resume, tuple(groups["review"]))
