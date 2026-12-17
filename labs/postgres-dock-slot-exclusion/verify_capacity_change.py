"""Exercise both actual lock orders between booking and capacity changes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic, sleep

import psycopg
from psycopg.errors import CheckViolation, InvalidTransactionState, LockNotAvailable

from booking import apply
from capacity_change import resize


def verify_capacity_change(base, admin):
    admin.execute(Path(__file__).with_name("capacity-change.sql").read_text(encoding="utf-8"))
    options = dict(base, options=base["options"] + " -c search_path=shared")
    start = datetime.now(timezone.utc).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    end = start + timedelta(hours=1)
    booked, full, resize_ok, resize_denied = ("BOOKED", 1), ("OCCUPIED", None), ("RESIZED", 2), ("EXISTING_BOOKINGS", None)

    def book(db, dock, name, lo=start, hi=end):
        return apply(db, "req-" + name, "book", name, 0, dock, lo, hi)

    def capacity(db, dock):
        return db.execute("SELECT places,revision FROM dock_capacity WHERE dock=%s", (dock,)).fetchone()

    with psycopg.connect(**options) as observer:
        cases = ("book-first", "resize-first", "resize-abort", "past", "ongoing")
        for dock in cases:
            observer.execute("INSERT INTO dock_capacity(dock,places) VALUES (%s,2)", (dock,))
            assert book(observer, dock, dock + "-base") == booked

        def compete(dock, lead, follow, lead_result, *, rollback=False):
            with (psycopg.connect(**options) as owner, psycopg.connect(**options) as contender,
                  ThreadPoolExecutor(max_workers=1) as pool):
                with owner.transaction(force_rollback=rollback):
                    assert lead(owner) == lead_result
                    pending = pool.submit(follow, contender)
                    deadline = monotonic() + 4
                    while owner.info.backend_pid not in observer.execute(
                            "SELECT pg_blocking_pids(%s)", (contender.info.backend_pid,)).fetchone()[0]:
                        assert not pending.done() and monotonic() < deadline, (dock, "missing lock wait")
                        sleep(.02)
                    assert capacity(observer, dock) == (2, 1)
                return pending.result(timeout=8)

        assert compete("book-first", lambda db: book(db, "book-first", "winner"),
                       lambda db: resize(db, "shrink-1", "book-first", 1, 1), booked) == resize_denied
        assert capacity(observer, "book-first") == (2, 1)
        assert apply(observer, "cancel-winner", "cancel", "winner", 1) == ("CANCELLED", 2)
        assert resize(observer, "shrink-1", "book-first", 1, 1) == resize_denied
        assert resize(observer, "shrink-new", "book-first", 1, 1) == resize_ok

        for dock, rollback, result in (("resize-first", False, full), ("resize-abort", True, booked)):
            assert compete(dock, lambda db: resize(db, "shrink-" + dock, dock, 1, 1),
                           lambda db: book(db, dock, "after-" + dock), resize_ok, rollback=rollback) == result
            assert capacity(observer, dock) == ((2, 1) if rollback else (1, 2))
        # Even with revision increment, malformed direct updates can't shrink below committed use.
        try:
            observer.execute("UPDATE dock_capacity SET places=1,revision=2 WHERE dock='resize-abort'")
        except CheckViolation as exc:
            assert exc.diag.constraint_name == "dock_capacity_change_peak"
        else:
            raise AssertionError("direct capacity update accepted despite two concurrent reservations")

        assert resize(observer, "shrink-resize-first", "resize-first", 1, 1) == resize_ok
        assert resize(observer, "shrink-resize-first", "resize-first", 1, 2) == ("KEY_CONFLICT", None)
        assert resize(observer, "stale-preview", "resize-first", 1, 2) == ("UNKNOWN_OR_STALE", None)
        assert resize(observer, "raise", "resize-first", 2, 2) == ("RESIZED", 3)
        assert book(observer, "resize-first", "new-after-raise") == booked
        assert book(observer, "resize-first", "after-resize-first") == full  # original request replay

        # Ended reservations are excluded; ongoing intervals still count.
        past_start, past_end = start - timedelta(days=3), end - timedelta(days=3)
        for key in ("old-1", "old-2"):
            assert book(observer, "past", key, past_start, past_end) == booked
        assert resize(observer, "shrink-past", "past", 1, 1) == resize_ok
        now = datetime.now(timezone.utc)
        for key in ("still-1", "still-2"):
            assert book(observer, "ongoing", key, now - timedelta(hours=1),
                        now + timedelta(hours=1)) == booked
        assert resize(observer, "shrink-ongoing", "ongoing", 1, 1) == resize_denied
        assert capacity(observer, "ongoing") == (2, 1)

        try:
            with observer.transaction():
                observer.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                resize(observer, "wrong-iso-resize", "past", 2, 2)
        except InvalidTransactionState as exc:
            assert exc.sqlstate == "25000"
        else:
            raise AssertionError("old snapshot used to resize")
        with psycopg.connect(**options) as owner, owner.transaction():
            owner.execute("SELECT 1 FROM dock_capacity WHERE dock='past' FOR NO KEY UPDATE")
            try:
                with observer.transaction():
                    observer.execute("SET LOCAL lock_timeout='200ms'")
                    resize(observer, "resize-timeout", "past", 2, 2)
            except LockNotAvailable as exc:
                assert exc.sqlstate == "55P03"
            else:
                raise AssertionError("missing capacity lock timeout")
        assert not observer.execute("SELECT 1 FROM capacity_change_receipt WHERE request_id IN "
                                    "('wrong-iso-resize','resize-timeout','shrink-resize-abort')").fetchall()
        assert resize(observer, "resize-timeout", "past", 2, 2) == ("RESIZED", 3)
        print("PASS online resize: booking first rejected 2→1; resize first rejected second van; rollback let it book")
        print("PASS expiry of old intervals, direct SQL guard, stable receipt, stale revision, lock timeout and retry")
