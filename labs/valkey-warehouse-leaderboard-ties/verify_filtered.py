"""Exercise Redis + SQLite with synthetic, independently supplied closed lists."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from award import Approval, Rejected, Rule, confirm, initialize
from filtered import SCRIPT, keys, review
from verify import interrupt, isolated_server

CHECK = TestCase()
SCORES = (("55", 150), ("9", 100), ("10", 100), ("11", 99), ("12", 95))
ELIGIBLE = ("9", "10", "11")
RULE = Rule(tenant=7, activity=21, period=1, version=3, expected=5, k=1, mode="ties", budget=2)


def load(cmd, rule, eligible=ELIGIBLE, scores=SCORES):
    """Only populate an unused test version. In production a separate publisher owns it."""
    _, (seal, board, roster) = keys(rule)
    CHECK.assertEqual(cmd("EXISTS", seal, board, roster), 0)
    args = [arg for member, score in scores for arg in (str(score), member)]
    CHECK.assertEqual(cmd("ZADD", board, *args), len(scores))
    if eligible:
        CHECK.assertEqual(cmd("SADD", roster, *eligible), len(eligible))
    CHECK.assertEqual(cmd("HSET", seal, "scores", str(len(scores)), "eligible", str(len(eligible))), 2)


def counts(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT (SELECT count(*) FROM release), "
                          "(SELECT count(*) FROM eligibility)").fetchone()


def exercise(path, cmd):
    initialize(path)
    load(cmd, RULE)
    prefix, (seal, board, roster) = keys(RULE)
    approved = review(cmd, RULE, 100, SCORES, ELIGIBLE)
    CHECK.assertEqual(approved.places(), ((1, "10", 100, 1), (2, "9", 100, 1)))
    CHECK.assertEqual(review(cmd, RULE, 100, SCORES[::-1], ELIGIBLE[::-1]), approved)
    CHECK.assertEqual(cmd("ZREVRANGE", board, "0", "0"), ["55"])
    # With spare seats, 99 still fails the threshold. Lowering it changes the
    # policy, even if the K=1 result happens to stay the same.
    spare = review(cmd, replace(RULE, k=4), 100, SCORES, ELIGIBLE)
    CHECK.assertEqual(spare.candidates, approved.candidates)
    changed_minimum = review(cmd, RULE, 99, SCORES, ELIGIBLE)
    CHECK.assertEqual(changed_minimum.places(), approved.places())
    with CHECK.assertRaisesRegex(Rejected, "over budget"):
        confirm(path, cmd, replace(approved, rule=replace(RULE, budget=1)))

    def swap(old, new):
        CHECK.assertEqual(cmd("SREM", roster, old), 1)
        CHECK.assertEqual(cmd("SADD", roster, new), 1)

    swap("10", "55")
    # The old count-only call still reports a complete board and a wrong winner.
    flat = cmd("EVAL_RO", SCRIPT, "3", seal, board, roster, prefix)
    CHECK.assertEqual(dict(zip(flat[::2], flat[1::2])), {"9": "100", "11": "99", "55": "150"})
    with CHECK.assertRaisesRegex(Rejected, "eligibility mismatch"):
        confirm(path, cmd, approved)
    swap("55", "10")
    swap("11", "12")  # Even a non-winner must match the frozen roster.
    with CHECK.assertRaisesRegex(Rejected, "eligibility mismatch"):
        confirm(path, cmd, approved)
    changed_roster = review(cmd, RULE, 100, SCORES, ("9", "10", "12"))
    CHECK.assertEqual(changed_roster.places(), approved.places())
    swap("12", "11")
    cmd("ZADD", board, "149", "55", "96", "12")  # same count and total, outside the intersection
    with CHECK.assertRaisesRegex(Rejected, "score mismatch"):
        confirm(path, cmd, approved)
    cmd("ZADD", board, "150", "55", "95", "12")
    with CHECK.assertRaisesRegex(Rejected, "manifest size mismatch"):
        review(cmd, RULE, 100, SCORES, ELIGIBLE[:2])
    with CHECK.assertRaisesRegex(Rejected, "not sealed"):
        review(cmd, replace(RULE, version=4), 100, SCORES, ELIGIBLE)
    with CHECK.assertRaisesRegex(Rejected, "invalid eligibility"):
        review(cmd, RULE, 100, SCORES, ("9", "10", "10"))
    with CHECK.assertRaisesRegex(Rejected, "invalid score"):
        review(cmd, RULE, 100, SCORES[:-1] + (("12", 95.5),), ELIGIBLE)
    with CHECK.assertRaisesRegex(Rejected, "invalid manifest size"):
        review(cmd, RULE, 100, SCORES, "123")
    with CHECK.assertRaisesRegex(Rejected, "invalid manifest size"):
        review(cmd, RULE, 100, SCORES, tuple(str(i) for i in range(1, 102)))
    with CHECK.assertRaisesRegex(Rejected, "preview changed"):
        confirm(path, cmd, replace(approved, candidates=(("55", 150),)))
    with CHECK.assertRaisesRegex(Rejected, "eligibility mismatch"):
        # Bypass the Python validator to exercise duplicate rejection in the script.
        args = [arg for member, points in SCORES for arg in (member, str(points))]
        cmd("EVAL_RO", SCRIPT, "3", seal, board, roster, prefix, "5", "3", *args, "9", "9", "10")
    CHECK.assertEqual(counts(path), (0, 0))
    print("count-only accepted 55; roster swaps and equal-total score changes blocked, releases=0")

    cmd("DEL", roster)
    with CHECK.assertRaisesRegex(Rejected, "count mismatch"):
        confirm(path, cmd, approved)
    CHECK.assertEqual(counts(path), (0, 0))
    cmd("SADD", roster, *ELIGIBLE)

    def interrupt_first(stage):
        if stage == "first":
            raise RuntimeError("stop after first seat")

    with CHECK.assertRaisesRegex(RuntimeError, "stop after first seat"):
        confirm(path, cmd, approved, checkpoint=interrupt_first)
    CHECK.assertEqual(counts(path), (0, 0))
    barrier = Barrier(2, timeout=5)

    def race(_):
        def after_check(stage):
            if stage == "checked":
                barrier.wait()
        return confirm(path, cmd, approved, checkpoint=after_check)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.map(race, range(2))
    CHECK.assertEqual(left, right)
    CHECK.assertEqual(left[1], approved.places())
    CHECK.assertEqual(counts(path), (1, 2))
    cmd("DEL", seal, board, roster)
    CHECK.assertEqual(confirm(path, cmd, approved), left)
    # Same seats must not authorize a different threshold, roster, or all-board decision.
    for other in (changed_minimum, changed_roster, Approval(RULE, approved.candidates)):
        with CHECK.assertRaisesRegex(Rejected, "already settled differently"):
            confirm(path, cmd, other)
    print("first seat rolled back; concurrent approvals and deleted-cache replay: releases=1 seats=10,9")

    fixed = replace(RULE, period=2, mode="fixed", budget=1)
    load(cmd, fixed)
    reviewed = review(cmd, fixed, 100, SCORES, ELIGIBLE)

    def replace_cache(stage):
        if stage == "checked":
            cmd("DEL", *keys(fixed)[1])

    CHECK.assertEqual(confirm(path, cmd, reviewed, checkpoint=replace_cache)[1], ((1, "10", 100, 1),))
    empty = replace(RULE, period=3)
    load(cmd, empty, ())
    nobody = review(cmd, empty, 100, SCORES, ())
    CHECK.assertEqual(confirm(path, cmd, nobody)[1], ())
    CHECK.assertEqual(counts(path), (3, 3))
    with closing(sqlite3.connect(path)) as db:
        summary = db.execute("""
            SELECT r.period, count(e.seat), count(DISTINCT e.member)
            FROM release r LEFT JOIN eligibility e ON r.id = e.release_id
            WHERE r.tenant=7 AND r.activity=21 GROUP BY r.period ORDER BY r.period
        """).fetchall()
        CHECK.assertEqual(summary, [(1, 2, 2), (2, 1, 1), (3, 0, 0)])
        CHECK.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        CHECK.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
    print("cache deleted after recheck: fixed=10; sealed empty roster: 0 seats; releases=3 seats=3")
    print("period / seats / members", summary)

    # Exercise the stated upper bounds and score cutoff without publishing a fourth round.
    maximum = str(2**64 - 1)
    full = tuple((str(n), n) for n in range(1, 100)) + ((maximum, 2**53 - 1),)
    roster = tuple(member for member, _ in full)
    boundary = replace(RULE, period=4, expected=100, k=2)
    load(cmd, boundary, roster, full)
    top = review(cmd, boundary, 0, full, roster)
    CHECK.assertEqual(top.candidates, ((maximum, 2**53 - 1), ("99", 99)))
    print("100 scores and 100 eligible: exact largest ID and score, top two selected")


def checked_client(raw):
    def cmd(*args):
        try:
            return raw("-e", *args)
        except subprocess.CalledProcessError as error:
            if (error.stderr or "").startswith("ERR award "):
                raise Rejected(error.stderr.strip()) from error
            raise
    return cmd


def verify(server, cli):
    with TemporaryDirectory(prefix="filtered-award-") as folder, isolated_server(server, cli) as raw:
        cmd = checked_client(raw)
        print("SQLite", sqlite3.sqlite_version, "Redis", cmd("HELLO", "3")["version"])
        exercise(Path(folder) / "awards.sqlite", cmd)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_filtered.py /path/to/redis-server /path/to/redis-cli")
    verify(*sys.argv[1:])
