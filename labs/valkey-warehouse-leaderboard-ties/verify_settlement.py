"""Recover a frozen leaderboard and its persisted approval using real loopback servers."""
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

from award import Rejected, confirm
from settlement import approve, prepare, publish, score, seal, setup, write
from verify import interrupt, isolated_server
from verify_award import BASE, FIXED, TIED, members, rejected


ROUND = BASE.scope
EVENTS = ((31, 150), (22, 140), (20, 130), (18, 120), (9, 100), (10, 90), (1, 90), (10, 10))
FINAL = 8  # independent close message for this fixture


def feed(db, scope, omit=None):
    for seq, (member, points) in enumerate(EVENTS, 1):
        if seq != omit:
            assert score(db, scope, seq, member, points) == "recorded"


def busy(path):
    # An actual second connection must not enter the writer transaction.
    try:
        with write(path, timeout=0):
            raise AssertionError("overlapping writers")
    except sqlite3.OperationalError as exc:
        assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY


@contextmanager
def blocked(reason):
    try:
        yield
    except sqlite3.IntegrityError as exc:
        assert str(exc) == reason, exc
    else:
        raise AssertionError("not blocked: " + reason)


def child(path, cmd, stage, status):
    if stage == "seal":
        with write(path) as db:
            seal(db, BASE, FINAL)
    elif stage == "cache":
        prepare(path, cmd, ROUND)
    elif stage == "approval":
        approve(path, prepare(path, cmd, ROUND), "review7", "ops1")
    elif stage in ("first", "committed"):
        def stop(point):
            if stage == point:
                os._exit(status)
        publish(path, cmd, ROUND, "review7", checkpoint=stop)
        raise AssertionError("checkpoint not reached")
    else:
        raise ValueError(stage)
    os._exit(status)


def crash(path, cmd, stage):
    status = 73
    proc = get_context("spawn").Process(target=child, args=(path, cmd, stage, status))
    proc.start()
    proc.join(20)
    if proc.is_alive():
        proc.terminate()
        proc.join(4)
        raise TimeoutError(stage)
    assert proc.exitcode == status, (stage, proc.exitcode)
    proc.close()


def ledger(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("""SELECT (SELECT count(*) FROM score_event), (SELECT count(*) FROM sealed),
                                    (SELECT count(*) FROM decision), (SELECT count(*) FROM release),
                                    (SELECT count(*) FROM eligibility)""").fetchone()


def limits(path, cmd):
    # Use a separate database and scope for a closed but unpayable round.
    denied = replace(BASE, tenant=9, budget=5)
    with write(path) as db:
        feed(db, denied.scope)
        seal(db, denied, FINAL)
    with rejected(path, "over budget"):
        approve(path, prepare(path, cmd, denied.scope), "unpayable", "ops1")
    with rejected(path, "score overflow"), write(path) as db:
        another = replace(BASE, period=3, expected=1)
        score(db, another.scope, 1, 1, 2**53 - 1)
        score(db, another.scope, 2, 1, 1)
        seal(db, another, 2)
    with rejected(path, "population mismatch"), write(path) as db:
        large = replace(BASE, period=4, expected=101)
        for i in range(1, 102):
            score(db, large.scope, i, i, 1)
        seal(db, large, 101)
    assert ledger(path) == (8, 1, 0, 0, 0)


def order(path, cmd):
    with write(path) as db:
        feed(db, ROUND, omit=6)
    with rejected(path, "not sealed"):
        prepare(path, cmd, ROUND)
    with rejected(path, "sequence mismatch"), write(path) as db:
        seal(db, BASE, FINAL)
    # Replace the missing sixth increment with the ninth. Same row count, members
    # and even scores, but this is not the complete prefix through sequence eight.
    with rejected(path, "sequence mismatch"), write(path) as db:
        assert score(db, ROUND, 9, 10, 90) == "recorded"
        seal(db, BASE, FINAL)
    assert ledger(path) == (7, 0, 0, 0, 0)
    with write(path) as db:
        assert score(db, ROUND, 6, 10, 90) == "recorded"
        busy(path)
    with rejected(path, "sequence mismatch"), write(path) as db:
        seal(db, BASE, 7)
    with rejected(path, "population mismatch"), write(path) as db:
        seal(db, replace(BASE, expected=6), FINAL)
    assert ledger(path) == (8, 0, 0, 0, 0)
    with write(path) as db:
        assert seal(db, BASE, FINAL) == "sealed"
        busy(path)
        db.rollback()
    assert ledger(path) == (8, 0, 0, 0, 0)
    crash(path, cmd, "seal")
    with write(path) as db:
        assert seal(db, BASE, FINAL) == "replay"
        assert score(db, ROUND, 8, 10, 10) == "replay"
    with rejected(path, "sequence conflict"), write(path) as db:
        score(db, ROUND, 8, 10, 11)
    with rejected(path, "round closed"), write(path) as db:
        score(db, ROUND, 9, 1, 400)
    with rejected(path, "different closure"), write(path) as db:
        seal(db, replace(BASE, version=4), FINAL)
    with blocked("round closed"), write(path) as db:
        db.execute("INSERT INTO score_event VALUES(7,21,1,9,'1',400)")
    with blocked("immutable"), write(path) as db:
        db.execute("DELETE FROM sealed")
    assert ledger(path) == (8, 1, 0, 0, 0)
    print("PASS gap, swapped seq 6/9, extra and population blocked; score/close writers busy; rollback then restart 8/1/0/0/0")
    print("PASS exact retry accepted; altered event, late score and new closure refused")


def recovery(path, cmd):
    crash(path, cmd, "cache")
    assert cmd("ZCARD", BASE.key) == 7
    reviewed = prepare(path, cmd, ROUND)
    assert members(reviewed.places()) == TIED
    with rejected(path, "approval required"):
        publish(path, cmd, ROUND, "review7")
    with blocked("approval required"):
        confirm(path, cmd, reviewed)
    with rejected(path, "decision differs"):
        approve(path, replace(reviewed, rule=replace(BASE, mode="fixed")), "review7", "ops1")
    with rejected(path, "decision differs"):
        approve(path, replace(reviewed, candidates=reviewed.candidates[:-1]), "review7", "ops1")
    assert ledger(path) == (8, 1, 0, 0, 0)
    crash(path, cmd, "approval")
    assert ledger(path) == (8, 1, 1, 0, 0)
    assert approve(path, reviewed, "review7", "ops1") == "replay"
    with rejected(path, "approval conflict"):
        approve(path, reviewed, "review7", "ops2")
    with rejected(path, "approval required"):
        publish(path, cmd, ROUND, "wrong")
    with blocked("immutable"), write(path) as db:
        db.execute("UPDATE decision SET reviewer='ops2'")
    print("PASS no approval, changed rule, trimmed ties and wrong request blocked; approval exit 8/1/1/0/0")

    # Even a change BELOW the cutoff at the same population must not be overwritten.
    assert cmd("ZREM", BASE.key, "1") == 1
    assert cmd("ZADD", BASE.key, "90", "8") == 1
    with rejected(path, "cache differs"):
        publish(path, cmd, ROUND, "review7")
    assert cmd("ZSCORE", BASE.key, "8") == 90
    # Operator removes only this corrupt laboratory fixture after investigating it.
    assert cmd("DEL", BASE.key) == 1
    # A cache change between full comparison and cutoff read cannot authorize a new list.
    def changed(*args):
        if args[0] == "EVAL_RO":
            cmd("ZADD", BASE.key, "200", "1")
        return cmd(*args)

    with rejected(path, "cutoff differs"):
        publish(path, changed, ROUND, "review7")
    assert cmd("DEL", BASE.key) == 1
    crash(path, cmd, "first")
    assert ledger(path) == (8, 1, 1, 0, 0)
    assert cmd("ZSCORE", BASE.key, "1") == 90
    assert cmd("DEL", BASE.key) == 1
    crash(path, cmd, "committed")
    assert ledger(path) == (8, 1, 1, 1, 6)
    assert cmd("DEL", BASE.key) == 1
    saved = publish(path, None, ROUND, "review7")
    assert members(saved[1]) == TIED
    assert [r[3] for r in saved[1]] == [1, 2, 3, 4, 5, 5]
    print("PASS tail swap and cutoff race refused; missing cache rebuilt; first row exit 0/0, commit exit 1/6")
    print("PASS replay without cache: 31 22 20 18 10 9; ranks 1 2 3 4 5 5")


def competing(path, cmd):
    rule = replace(BASE, period=2, mode="fixed", budget=5)
    with write(path) as db:
        feed(db, rule.scope)
        seal(db, rule, FINAL)
    reviewed = prepare(path, cmd, rule.scope)
    with rejected(path, "approval conflict"):
        approve(path, reviewed, "review7", "ops1")
    gate = Barrier(2, timeout=6)

    def worker(request):
        gate.wait()
        try:
            return approve(path, reviewed, request, "ops2")
        except Rejected as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(worker, ("next1", "next2")))
    assert sorted(outcomes) == ["approval conflict", "approved"]
    winner = ("next1", "next2")[outcomes.index("approved")]
    result = publish(path, cmd, rule.scope, winner)
    assert members(result[1]) == FIXED
    assert ledger(path) == (16, 2, 2, 2, 11)
    print("PASS competing approvals: one winner, other period fixed 5; totals 16/2/2/2/11")


def verify(server, cli):
    with TemporaryDirectory(prefix="award-close-") as directory:
        path = Path(directory) / "ledger.sqlite"
        setup(path)
        with isolated_server(server, cli) as cmd:
            order(path, cmd)
            recovery(path, cmd)
            competing(path, cmd)
            limit_db = Path(directory) / "limits.sqlite"
            setup(limit_db)
            limits(limit_db, cmd)
            print("PASS 6 winners on budget 5: no decision; 101 participants and score overflow rejected")
        with closing(sqlite3.connect(path)) as db:
            summary = db.execute("""SELECT s.period, s.through_seq, d.reviewer, COUNT(*) AS recipients,
       SUM(e.competition_rank = 5) AS fifths
FROM sealed s JOIN decision d USING (tenant, activity, period)
JOIN release r USING (tenant, activity, period)
JOIN eligibility e ON e.release_id = r.id
WHERE s.tenant = 7 AND s.activity = 21
GROUP BY s.period, s.through_seq, d.reviewer ORDER BY s.period""").fetchall()
            assert summary == [(1, 8, "ops1", 6, 2), (2, 8, "ops2", 5, 1)]
            print("PASS period / final sequence / reviewer / recipients / fifths", summary)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert not Path(directory).exists()
    print("PASS integrity ok, temporary settlement removed")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("run without -O: verify_settlement.py server cli")
    signal.signal(signal.SIGTERM, interrupt)
    verify(*sys.argv[1:])
