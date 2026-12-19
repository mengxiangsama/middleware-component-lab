"""Real InnoDB reads, independent writes and expiration without a status update."""
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path
import time

import pymysql

from live_page import WALLET, RefreshRequired, live_page, read_slice


@contextmanager
def expect(error, reason):
    try:
        yield
    except error as exc:
        assert reason in str(exc), exc
    else:
        raise AssertionError(f"expected {reason}")


def ids(page):
    return [item[0] for item in page.items]


def revision(cur, account):
    cur.execute("SELECT revision FROM wallet_revision WHERE account_id=%s", (account,))
    return cur.fetchone()[0]


def issue(cur, account, number, issued_at, status=0):
    cur.execute("INSERT INTO coupon_issue(account_id,issue_id,issued_at,status) VALUES (%s,%s,%s,%s)",
                (account, number, issued_at, status))


def exercise_live(cfg):
    cfg = {**cfg, "database": "coupon_wallet", "autocommit": True}
    with closing(pymysql.connect(**cfg)) as writer, writer.cursor() as w, \
            closing(pymysql.connect(**cfg)) as reader, reader.cursor() as c:
        # The offline fixture contains only single-statement triggers.
        for statement in Path(__file__).with_name("revision.sql").read_text().split(";"):
            if statement.strip():
                w.execute(statement)
        assert revision(c, 7) == revision(c, 8) == 0
        w.execute("INSERT INTO wallet_revision(account_id) VALUES (70),(80),(90),(110)")
        w.execute("SELECT UTC_TIMESTAMP(6)")
        instant = w.fetchone()[0]
        issued = instant - timedelta(days=1)
        for number, status in [(41, 0), (42, 0), (43, 0), (40, 1), (48, 2)]:
            issue(w, 70, number, issued, status)
        issue(w, 80, 41, issued)
        issue(w, 80, 42, issued)

        # Two autocommit reads with the same cutoff. Use a distinct connection in the gap.
        c.execute(WALLET + "SELECT COUNT(*) FROM wallet WHERE display_status='AVAILABLE'",
                  dict(account=70, as_of=instant))
        total = c.fetchone()[0]
        w.execute("UPDATE coupon_issue SET status=1 WHERE account_id=70 AND issue_id=42")
        meta, rows = read_slice(c, 70, "available", None, 10, as_of=instant)
        assert total == 3 and meta[3:] == (2, 2, 1) and [v[0] for v in rows] == [43, 41]
        meta, rows = read_slice(c, 70, "available", (issued, 41), 10, as_of=instant)
        assert meta[3:] == (2, 2, 1) and not rows
        print("PASS split count=3, after use rows=[43,41]; single read totals=2/2, past end=[]")
        w.execute("UPDATE coupon_issue SET status=0 WHERE account_id=70 AND issue_id=42")

        first = live_page(cfg, 70, "available", limit=2)
        token = first.more
        assert ids(first) == [43, 42] and (first.available, first.history) == (3, 1)
        assert token.next_expiry is None and token.revision == revision(c, 70)
        assert ids(live_page(cfg, 70, "history")) == [40]
        empty = live_page(cfg, 90, "available")
        assert (empty.available, empty.history, empty.items, empty.more) == (0, 0, (), None)
        with expect(RuntimeError, "unprovisioned"):
            live_page(cfg, 999, "available")
        for account, tab in [(80, "available"), (70, "history")]:
            with expect(ValueError, "cursor outside"):
                live_page(cfg, account, tab, previous=token)
        with expect(ValueError, "invalid wallet request"):
            live_page(cfg, 70, "internal_review")
        issue(w, 80, 43, issued)
        tail = live_page(cfg, 70, "available", previous=token)
        assert tail.available == 3 and ids(tail) == [41] and tail.more is None
        print("PASS ties [43,42] -> [41], empty=0/0, other account independent, wrong scope refused")

        def swap():
            writer.begin()
            assert w.execute("UPDATE coupon_issue SET status=1 WHERE account_id=70 AND issue_id=41") == 1
            issue(w, 70, 44, issued)

        swap()
        assert revision(w, 70) == token.revision + 2
        assert live_page(cfg, 70, "available", previous=token) == tail
        writer.rollback()
        assert revision(c, 70) == token.revision
        assert live_page(cfg, 70, "available", previous=token) == tail
        swap()
        writer.commit()
        with expect(RefreshRequired, "wallet changed"):
            live_page(cfg, 70, "available", previous=token)
        meta, stale = read_slice(c, 70, "available", (token.issued_at, token.issue_id), 2)
        assert meta[3] == 3 and not stale  # raw keyset missed 44
        fresh = live_page(cfg, 70, "available")
        assert ids(fresh) == [44, 43, 42] and (fresh.available, fresh.history) == (3, 2)
        print("PASS rollback kept cursor; swap total=3, unchecked tail=[], refresh=[44,43,42]")

        left = live_page(cfg, 70, "available", limit=1)
        right = live_page(cfg, 80, "available", limit=1)
        assert w.execute("UPDATE coupon_issue SET account_id=80 WHERE account_id=70 AND issue_id=44") == 1
        for account, state in [(70, left), (80, right)]:
            with expect(RefreshRequired, "wallet changed"):
                live_page(cfg, account, "available", previous=state.more)
        right = live_page(cfg, 80, "available", limit=1)
        assert w.execute("DELETE FROM coupon_issue WHERE account_id=80 AND issue_id=44") == 1
        with expect(RefreshRequired, "wallet changed"):
            live_page(cfg, 80, "available", previous=right.more)
        print("PASS changed owner invalidated both wallets, delete invalidated destination")

        for number, status in [(65, 0), (64, 0), (63, 1), (62, 1)]:
            issue(w, 110, number, issued, status)
        w.execute("""UPDATE coupon_issue SET expires_at=UTC_TIMESTAMP(6) + INTERVAL 3 SECOND
                     WHERE account_id=110 AND issue_id=65""")
        available = live_page(cfg, 110, "available", limit=1)
        history = live_page(cfg, 110, "history", limit=1)
        assert ids(available) == [65] and ids(history) == [63]
        deadline = available.more.next_expiry
        assert deadline is not None and deadline == history.more.next_expiry
        assert (available.available, available.history) == (2, 2)
        until = time.monotonic() + 8
        while True:
            c.execute("SELECT UTC_TIMESTAMP(6)")
            if c.fetchone()[0] >= deadline:
                break
            if time.monotonic() > until:
                raise AssertionError("database clock did not reach expiry")
            time.sleep(0.05)
        assert revision(c, 110) == available.more.revision == history.more.revision
        for tab, state in [("available", available), ("history", history)]:
            with expect(RefreshRequired, "wallet time changed"):
                live_page(cfg, 110, tab, previous=state.more)
        c.execute("SELECT status FROM coupon_issue WHERE account_id=110 AND issue_id=65")
        assert c.fetchone() == (0,)
        fresh = live_page(cfg, 110, "history")
        assert (fresh.available, fresh.history) == (1, 3)
        assert fresh.items == ((65, "EXPIRED"), (63, "USED"), (62, "USED"))
        assert ids(live_page(cfg, 110, "available")) == [64]
        print("PASS no write, #65 expired: both cursors refresh, totals 2/2 -> 1/3, stored=0")
