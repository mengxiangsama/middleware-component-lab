"""Compare ranking rules, then interrupt and race real SQLite writers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from multiprocessing import get_context
import os
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from award import MAX_CANDIDATES, Rejected, Rule, confirm, initialize, preview
from verify import interrupt, isolated_server


BASE = Rule(tenant=7, activity=21, period=1, version=3, expected=7, k=5, mode="ties", budget=6)
SCORES = ("150", "31", "140", "22", "130", "20", "120", "18", "100", "9", "100", "10", "90", "1")
FIXED = ("31", "22", "20", "18", "10")
TIED = FIXED + ("9",)
CONFLICT = "round already settled differently"


def counts(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT (SELECT count(*) FROM release), (SELECT count(*) FROM eligibility)").fetchone()


def members(rows):
    return tuple(row[1] for row in rows)


@contextmanager
def rejected(path, reason):
    before = counts(path)
    try:
        yield
    except Rejected as error:
        assert str(error) == reason, error
    else:
        raise AssertionError("not blocked: " + reason)
    assert counts(path) == before


def writer(path, cmd, approved, stage, code):
    def stop(point):
        if point == stage:
            os._exit(code)
    confirm(path, cmd, approved, checkpoint=stop)


def crash(path, cmd, approved, stage, code):
    p = get_context("spawn").Process(target=writer, args=(path, cmd, approved, stage, code))
    p.start()
    p.join(15)
    if p.is_alive():
        p.terminate()
        p.join(4)
        raise TimeoutError(stage)
    assert p.exitcode == code, p.exitcode
    p.close()


def changed_board(path, cmd):
    rule = replace(BASE, k=2, activity=22, expected=5)
    cmd("ZADD", rule.key, "100", "1", "90", "9", "90", "10", "90", "11", "80", "12")
    lower = cmd("ZRANGE", rule.key, "1", "1", "REV", "WITHSCORES")[0][1]
    cmd("ZADD", rule.key, "95", "11")
    mixed = cmd("ZRANGE", rule.key, "+inf", str(lower), "BYSCORE", "REV")
    assert lower == 90 and len(mixed) == 4
    assert members(preview(cmd, rule).places()) == ("1", "11")
    cmd("ZADD", rule.key, "100", "11")
    podium = preview(cmd, replace(rule, k=3))
    assert [row[3] for row in podium.places()] == [1, 1, 3, 3]
    print("PASS score changed between reads: old boundary 90 selected 4, EVAL_RO selected 2")

    # Simulate a violated freeze. Same size and cutoff, different person outside the fixed seats.
    cmd("ZADD", BASE.key, *SCORES[:-2])
    with rejected(path, "board size mismatch"):
        preview(cmd, BASE)
    cmd("ZADD", BASE.key, *SCORES[-2:])
    print("PASS 6/7 participants blocked even with all winners present")
    assert cmd("ZRANGE", BASE.key, "0", "4", "REV")[-1] == "9"
    fixed = replace(BASE, mode="fixed")
    approved = preview(cmd, fixed)
    assert members(approved.places()) == FIXED
    cmd("ZREM", BASE.key, "9")
    cmd("ZADD", BASE.key, "100", "8")
    assert preview(cmd, fixed).places() == approved.places()
    with rejected(path, "preview changed"):
        confirm(path, cmd, approved)
    cmd("ZREM", BASE.key, "8")
    cmd("ZADD", BASE.key, "100", "9")
    with rejected(path, "over budget"):
        confirm(path, cmd, preview(cmd, replace(BASE, budget=5)))
    assert counts(path) == (0, 0)
    print("PASS raw seat 5 = 9, numeric seat 5 = 10; changed tie group and 5-seat budget blocked")


def recovery(path, cmd):
    approved = preview(cmd, BASE)
    assert members(approved.places()) == TIED
    assert approved.places()[-2:] == ((5, "10", 100, 5), (6, "9", 100, 5))
    crash(path, cmd, approved, "first", 81)
    assert counts(path) == (0, 0)
    crash(path, cmd, approved, "committed", 82)
    assert counts(path) == (1, 6)
    cmd("DEL", BASE.key)
    receipt = confirm(path, None, approved)
    assert receipt[1] == approved.places() and confirm(path, None, approved) == receipt
    for edit in [dict(k=4), dict(expected=8), dict(version=4), dict(mode="fixed"), dict(budget=8)]:
        with rejected(path, CONFLICT):
            confirm(path, None, replace(approved, rule=replace(BASE, **edit)))
    with rejected(path, CONFLICT):
        confirm(path, None, replace(approved, candidates=approved.candidates[:-1]))
    print("PASS exit after first row: 0/0; after commit: 1/6; replay without board, changed request refused")

    # No durable decision: a missing board must never produce a fabricated empty award list.
    rule = replace(BASE, tenant=8, mode="fixed", budget=5)
    cmd("ZADD", rule.key, *SCORES)
    waiting = preview(cmd, rule)
    cmd("DEL", rule.key)
    with rejected(path, "missing closed board"):
        confirm(path, cmd, waiting)
    cmd("ZADD", rule.key, *SCORES)
    with closing(sqlite3.connect(path)) as locker:
        locker.execute("BEGIN IMMEDIATE")
        try:
            confirm(path, cmd, waiting, timeout=0)
        except sqlite3.OperationalError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("expected writer contention")
        assert counts(path) == (1, 6)
        locker.rollback()
    other = confirm(path, cmd, waiting)
    assert other[0] != receipt[0] and members(other[1]) == FIXED
    assert counts(path) == (2, 11)
    print("PASS missing source and SQLITE_BUSY: no writes; retry for other tenant saved 5")


def race(path, cmd, period, different):
    rule = replace(BASE, period=period)
    cmd("ZADD", rule.key, *SCORES)
    first = preview(cmd, rule)
    second = preview(cmd, replace(rule, mode="fixed")) if different else first
    gate = Barrier(2, timeout=6)

    def attempt(approved):
        try:
            return confirm(path, cmd, approved, checkpoint=lambda s: gate.wait() if s == "checked" else None)
        except Rejected as exc:
            assert str(exc) == CONFLICT
            return None

    before = counts(path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(attempt, [first, second])
    if different:
        assert (a is None) != (b is None)
    else:
        assert a == b and a is not None
    winner = first if a else second
    assert (a or b) == confirm(path, None, winner)
    assert counts(path) == (before[0] + 1, before[1] + len(winner.places()))


def limits(path, cmd):
    rule = replace(BASE, period=4, k=1, mode="fixed", expected=MAX_CANDIDATES)
    key = rule.key
    pairs = [item for n in range(1, MAX_CANDIDATES + 1) for item in ("1", str(n))]
    cmd("ZADD", key, *pairs)
    assert len(preview(cmd, rule).candidates) == MAX_CANDIDATES
    cmd("ZADD", key, "1", str(MAX_CANDIDATES + 1))
    with rejected(path, "too many candidates"):
        preview(cmd, replace(rule, expected=MAX_CANDIDATES + 1))
    for score, member, reason in [
            ("100", "09", "invalid member"), ("1.5", "9", "invalid score"),
            ("9007199254740993", "9", "invalid score"), ("0", str(2**64), "invalid member")]:
        cmd("DEL", key)
        cmd("ZADD", key, score, member)
        with rejected(path, reason):
            preview(cmd, replace(rule, expected=1))
    cmd("DEL", key)
    cmd("ZADD", key, "0", "9", "0", str(2**64 - 1))
    wide = preview(cmd, replace(rule, k=5, expected=2))
    assert members(confirm(path, cmd, wide)[1]) == ("18446744073709551615", "9")
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE eligibility SET member='8' WHERE member='18446744073709551615'")
        db.commit()
        with rejected(path, "receipt mismatch"):
            confirm(path, None, wide)
        db.execute("UPDATE eligibility SET member='18446744073709551615' WHERE member='8'")
        db.commit()
    assert members(confirm(path, None, wide)[1])[0] == "18446744073709551615"
    print("PASS same-size receipt corruption refused; restored original receipt")
    print("PASS ties 100 accepted, 101 blocked; invalid IDs and scores rejected; short board kept UInt64 ID")


def verify(server, cli):
    with TemporaryDirectory(prefix="award-ledger-") as folder:
        path = Path(folder) / "ledger.sqlite"
        initialize(path)
        with isolated_server(server, cli) as cmd:
            changed_board(path, cmd)
            recovery(path, cmd)
            race(path, cmd, 2, False)
            race(path, cmd, 3, True)
            print("PASS concurrent same request: one receipt; conflicting rules: one winner")
            limits(path, cmd)
        with closing(sqlite3.connect(path)) as db:
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert counts(path)[0] == 5
    assert not Path(folder).exists()
    print(f"PASS SQLite {sqlite3.sqlite_version}, integrity ok, temporary ledger removed")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("run without -O: verify_award.py /path/to/server /path/to/cli")
    signal.signal(signal.SIGTERM, interrupt)
    verify(*sys.argv[1:])
