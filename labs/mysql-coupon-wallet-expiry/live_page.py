"""One read view per wallet response. Cursors are server-side state, not client input."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pymysql


WALLET = Path(__file__).with_name("wallet.sql").read_text(encoding="utf-8")
TAB = {
    "available": ("AVAILABLE",),
    "history": ("USED", "EXPIRED"),
    "internal_review": ("REVIEW",),
}


class RefreshRequired(Exception):
    """Discard the old list and start a new first page."""


@dataclass(frozen=True)
class Continuation:
    account: int
    tab: str
    revision: int
    observed_at: datetime
    next_expiry: datetime | None
    issued_at: datetime
    issue_id: int


@dataclass(frozen=True)
class Page:
    available: int
    history: int
    items: tuple[tuple[int, str], ...]
    more: Continuation | None


def read_slice(cur, account, tab, after, limit, *, as_of=None, versioned=False):
    """A fixed UTC time is for the classification fixture. Live requests use the database clock."""
    states = TAB[tab]
    params = dict(account=account, as_of=as_of, take=limit + 1, states=states, **TAB)
    seek = ""
    if after is not None:
        params.update(issued=after[0], issue=after[1])
        seek = """AND (issued_at < %(issued)s
                   OR (issued_at = %(issued)s AND issue_id < %(issue)s))"""
    revision = "(SELECT revision FROM wallet_revision WHERE account_id=%(account)s)" if versioned else "NULL"
    # The deadline includes coupons on other pages, including those already rendered.
    # A totals row survives even if the page is empty or the cursor is past the end.
    cur.execute(WALLET + f""",
        totals AS (
            SELECT COUNT(CASE WHEN display_status IN %(available)s THEN 1 END) AS available,
                   COUNT(CASE WHEN display_status IN %(history)s THEN 1 END) AS history,
                   COUNT(CASE WHEN display_status IN %(internal_review)s THEN 1 END) AS review_count,
                   MIN(CASE WHEN display_status IN %(available)s THEN expires_at END) AS next_expiry
            FROM wallet
        ), slice_rows AS (
            SELECT issue_id, issued_at, display_status FROM wallet
            WHERE display_status IN %(states)s {seek}
            ORDER BY issued_at DESC, issue_id DESC LIMIT %(take)s
        )
        SELECT p.as_of, {revision}, t.next_expiry, t.available, t.history, t.review_count,
               s.issue_id, s.issued_at, s.display_status
        FROM params p CROSS JOIN totals t LEFT JOIN slice_rows s ON TRUE
        ORDER BY s.issued_at DESC, s.issue_id DESC""", params)
    result = cur.fetchall()
    return result[0][:6], [row[6:] for row in result if row[6] is not None]


def live_page(cfg, account, tab, *, previous=None, limit=20):
    """cfg selects the primary database. Use only authenticated account and trusted prior state."""
    if type(account) is not int or account <= 0 or tab not in ("available", "history"):
        raise ValueError("invalid wallet request")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid page size")
    after = None
    if previous is not None:
        if not isinstance(previous, Continuation) or (previous.account, previous.tab) != (account, tab):
            raise ValueError("cursor outside this wallet or tab")
        after = previous.issued_at, previous.issue_id

    # A new statement on a fresh connection, never an old transaction from page one.
    with closing(pymysql.connect(**{**cfg, "autocommit": True})) as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        meta, rows = read_slice(cur, account, tab, after, limit, versioned=True)

    now, revision, deadline, available, history, _ = meta
    if revision is None:
        raise RuntimeError("unprovisioned wallet")
    if previous is not None:
        if revision != previous.revision:
            raise RefreshRequired("wallet changed")
        if now < previous.observed_at or (previous.next_expiry is not None and now >= previous.next_expiry):
            raise RefreshRequired("wallet time changed")

    more = None
    if len(rows) > limit:
        issue_id, issued_at, _ = rows[limit - 1]
        more = Continuation(account, tab, revision, now, deadline, issued_at, issue_id)
    return Page(available, history, tuple((i, status) for i, _, status in rows[:limit]), more)
