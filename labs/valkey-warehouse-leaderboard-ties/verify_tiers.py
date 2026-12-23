"""Exercise score tiers against a real Valkey server and SQLite eligibility ledger."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from award import Rejected, confirm, initialize, preview
from score_tiers import TierRule, review
from verify import interrupt, isolated_server

RULE = TierRule(7, 21, 1, 3, expected=7, tiers=3, budget=6)
CLOSED = (("1", 100), ("2", 100), ("3", 90), ("9", 80),
          ("10", 80), ("11", 80), ("12", 70))


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def verify(cmd, path):
    initialize(path)
    key = RULE.full_board().key
    try:
        replace(RULE, expected=101)
    except ValueError:
        pass
    else:
        raise AssertionError("oversize board accepted")
    check(cmd("ZADD", key, "100", "1", "100", "2", "90", "3", "80", "9",
              "80", "10", "80", "11", "70", "12"), 7)

    def counts():
        with closing(sqlite3.connect(path)) as db:
            return db.execute("SELECT (SELECT count(*) FROM release), "
                              "(SELECT count(*) FROM eligibility)").fetchone()

    def blocked(reason, operation):
        before = counts()
        try:
            operation()
        except Rejected as exc:
            check(str(exc), reason)
        else:
            raise AssertionError("expected rejection: " + reason)
        check(counts(), before)

    ordinary = preview(cmd, replace(RULE.full_board(), k=3))
    check(len(ordinary.places()), 3)
    approved = review(cmd, RULE, CLOSED)
    check(approved, review(cmd, RULE, CLOSED[::-1]))
    check([p[1] for p in approved.places()], ["2", "1", "3", "11", "10", "9"])
    check([p[3] for p in approved.places()], [1, 1, 3, 4, 4, 4])
    check(len(review(cmd, replace(RULE, tiers=8, budget=7), CLOSED).places()), 7)
    print("top 3 positions with ties: 3; top 3 scores: 6; ranks=1,1,3,4,4,4")

    blocked("missing closed board", lambda: review(cmd, replace(RULE, period=2), CLOSED))
    blocked("board size mismatch", lambda: review(cmd, replace(RULE, expected=6), CLOSED[:-1]))
    short = review(cmd, replace(RULE, budget=5), CLOSED)
    blocked("over budget", lambda: confirm(path, cmd, short))
    blocked("invalid member or score", lambda: review(cmd, RULE, CLOSED[:-1] + CLOSED[:1]))
    # Even a change below the winning tiers invalidates the approved snapshot.
    check(cmd("ZADD", key, "71", "12"), 0)
    blocked("closed board differs from manifest", lambda: confirm(path, cmd, approved))
    check(cmd("ZADD", key, "70", "12"), 0)

    def fail(stage):
        if stage == "first":
            raise Rejected("interrupted")

    blocked("interrupted", lambda: confirm(path, cmd, approved, checkpoint=fail))
    check(counts(), (0, 0))
    print("budget=5, duplicate ID, changed non-winner, first insert failure: 0 releases")

    barrier = Barrier(2)

    def publish():
        def pause(stage):
            if stage == "checked":
                barrier.wait(timeout=5)
        return confirm(path, cmd, approved, checkpoint=pause)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = [pool.submit(publish) for _ in range(2)]
        saved = left.result()
        check(saved, right.result())
    check(saved[1], approved.places())
    check(counts(), (1, 6))
    blocked("round already settled differently", lambda: confirm(path, cmd, ordinary))
    check(cmd("DEL", key), 1)
    check(confirm(path, cmd, approved), saved)
    check(counts(), (1, 6))
    print("two confirmations: 1 release, 6 seats; rule switch blocked; cache-free retry OK")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_tiers.py /path/to/valkey-server /path/to/valkey-cli")
    with TemporaryDirectory(prefix="tier-receipt-") as folder:
        with isolated_server(*sys.argv[1:]) as query:
            verify(query, Path(folder) / "receipts.db")
