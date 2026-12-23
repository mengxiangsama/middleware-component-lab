"""Verify an independently ordered positive score journal and a real Redis cutoff."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from award import Rule, preview
from settlement import approve, prepare, publish, score, seal, seal_arrival, setup, write
from verify import interrupt, isolated_server
from verify_award import counts, crash, members, rejected


RULE = Rule(tenant=7, activity=41, period=1, version=3, expected=7,
            k=5, mode="fixed", budget=5)
EVENTS = ((31, 150), (22, 140), (20, 130), (18, 120),
          (9, 20), (8, 100), (10, 100), (9, 80))
THROUGH = 8  # Supplied by the closing service, not inferred from received message count.
WON = ("31", "22", "20", "18", "8")


def record(db, rule, seq, events=EVENTS):
    return score(db, rule.scope, seq, *events[seq - 1])


def alternate(path, cmd, events, rule=RULE):
    setup(path)
    with write(path) as db:
        for seq in range(1, THROUGH + 1):
            record(db, rule, seq, events)
        seal_arrival(db, rule, THROUGH)
    return prepare(path, cmd, rule.scope)


def close_round(path):
    setup(path)
    scope = RULE.scope
    with write(path) as db:
        # Eight deliveries for eight expected events, but sequence 6 is still absent.
        for seq in (8, 7, 5, 4, 3, 2, 1):
            assert record(db, RULE, seq) == "recorded"
        assert record(db, RULE, 7) == "replay"
    with rejected(path, "sequence mismatch"), write(path) as db:
        seal_arrival(db, RULE, THROUGH)
    with rejected(path, "sequence conflict"), write(path) as db:
        score(db, scope, 7, 8, 100)
    with write(path) as db:
        assert record(db, RULE, 6) == "recorded"
        assert seal_arrival(db, RULE, THROUGH) == "sealed"
    with write(path) as db:
        assert record(db, RULE, 6) == "replay"
        assert seal_arrival(db, RULE, THROUGH) == "replay"
    with rejected(path, "different closure"), write(path) as db:
        seal(db, RULE, THROUGH)
    with rejected(path, "round closed"), write(path) as db:
        score(db, scope, 9, 10, 5)
    with rejected(path, "first arrival requires fixed seats"), write(path) as db:
        seal_arrival(db, replace(RULE, mode="ties"), THROUGH)
    print("CHECK gap/conflict/late/policy_change=blocked replay=once")


def review(path, root, cmd):
    actual = prepare(path, cmd, RULE.scope)
    raw = cmd("ZRANGE", RULE.key, "0", "4", "REV")
    numeric = preview(cmd, RULE)
    assert raw[-1] == "9" and members(numeric.places())[-1] == "10"
    assert actual.candidates[-3:] == (("8", 100), ("10", 100), ("9", 100))
    assert members(actual.places()) == WON
    assert actual.standings[-3:] == (("10", 100, 7), ("9", 100, 8), ("8", 100, 6))
    print("CHECK raw=9 numeric=10 first=8 reached=8@6,10@7,9@8")

    # Same rule, people and final Redis scores, but two different source histories.
    swapped = alternate(root / "swapped.db", cmd, EVENTS[:5] + (EVENTS[6], EVENTS[5], EVENTS[7]))
    assert members(swapped.places())[-1] == "10"
    same_seats = alternate(root / "changed.db", cmd, (EVENTS[1], EVENTS[0]) + EVENTS[2:])
    assert same_seats.places() == actual.places()
    for changed in (numeric, swapped, same_seats):
        with rejected(path, "decision differs"):
            approve(path, changed, "original", "operator")
    assert approve(path, actual, "original", "operator") == "approved"
    assert approve(path, actual, "original", "operator") == "replay"
    with rejected(path, "approval conflict"):
        approve(path, actual, "other", "operator")
    print("CHECK same_scores_changed_winner=10 same_seats_changed_history=blocked")
    return actual


def release(path, cmd, approved):
    # A cache with the right size but a changed score must not be overwritten.
    cmd("ZADD", RULE.key, "101", "9")
    with rejected(path, "cache differs"):
        publish(path, cmd, RULE.scope, "original")
    assert cmd("ZSCORE", RULE.key, "9") == 101
    # Test fixture only: simulate losing the cache after review.
    cmd("DEL", RULE.key)
    assert prepare(path, cmd, RULE.scope) == approved
    crash(path, cmd, approved, "first", 73)
    assert counts(path) == (0, 0)

    ready = Barrier(2)

    def replay():
        def synchronize(stage):
            if stage == "checked":
                ready.wait(timeout=6)
        return publish(path, cmd, RULE.scope, "original", checkpoint=synchronize)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(replay), pool.submit(replay)
        receipt = a.result(timeout=12)
        assert b.result(timeout=12) == receipt
    assert members(receipt[1]) == WON and counts(path) == (1, 5)
    assert cmd("DEL", RULE.key) == 1
    assert publish(path, cmd, RULE.scope, "original") == receipt
    assert cmd("EXISTS", RULE.key) == 0
    with rejected(path, "approval required"):
        publish(path, cmd, RULE.scope, "other")
    with closing(sqlite3.connect(path)) as db:
        saved = db.execute("""SELECT seat,member,score,competition_rank
                              FROM eligibility ORDER BY seat""").fetchall()
        assert tuple(saved) == receipt[1]
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    print("CHECK cache_conflict=blocked exit73=0/0 concurrent=1/5 replay_without_cache=1/5")
    print("CHECK seats", saved)


def verify(server, cli):
    with TemporaryDirectory(prefix="arrival-") as folder, isolated_server(server, cli) as cmd:
        root = Path(folder)
        path = root / "round.db"
        print(f"SQLite {sqlite3.sqlite_version}")
        close_round(path)
        approved = review(path, root, cmd)
        release(path, cmd, approved)
        six = replace(RULE, period=2, k=6, budget=6)
        other = alternate(root / "six.db", cmd, EVENTS, six)
        assert other.places()[-2:] == ((5, "8", 100, 5), (6, "10", 100, 5))
        print("CHECK six_seats=8,10 ranks=5,5")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("use python3 -B verify_arrival.py /path/to/redis-server /path/to/redis-cli")
    signal.signal(signal.SIGTERM, interrupt)
    verify(*sys.argv[1:])
