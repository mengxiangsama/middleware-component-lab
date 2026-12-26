"""Exercise real ranking, durable eligibility and an independent PostgreSQL awards wallet."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from multiprocessing import get_context
import json
import os
from pathlib import Path
import signal
import sys
from threading import Barrier, Event
import time

import psycopg

from award import Rejected
from filtered import keys
from score_tiers import GradedRule, TierRule
from settlement import seal_tiers
from settlement import approve, prepare, publish, score, seal, seal_filtered, setup, write
from verify import interrupt, isolated_server
from verify_arrival import EVENTS, RULE as ARRIVAL_RULE, WON, alternate
from verify_award import BASE, FIXED, TIED, members
from verify_filtered import ELIGIBLE, RULE, SCORES, checked_client
from verify_settlement import FINAL, feed
from verify_history import reject_import, remove_guards_for_test
from upgrade_guards import install
from wallet import SCHEMA, pay_round


SECOND = replace(BASE, period=2, mode="fixed", budget=5)
SUMMARY = """SELECT period, count(*), sum(points),
       array_agg(member ORDER BY seat) AS recipients
FROM prize_credit WHERE tenant=7 AND activity=21
GROUP BY period ORDER BY period"""
BALANCES = """SELECT member, balance FROM prize_account
WHERE tenant=7 ORDER BY member"""


@contextmanager
def refused(reason):
    try:
        yield
    except Rejected as exc:
        assert str(exc) == reason, exc
    else:
        raise AssertionError("not rejected: " + reason)


def child(path, opts, stage, target, rule, request):
    def stop(point, member):
        if (point, member) == (stage, target):
            os._exit(74)

    with psycopg.connect(**opts) as db:
        pay_round(path, db, rule.scope, request, checkpoint=stop)
    raise AssertionError("checkpoint not reached")


def crash(path, opts, stage, target, rule=BASE, request="review7"):
    proc = get_context("spawn").Process(target=child, args=(path, opts, stage, target, rule, request))
    proc.start()
    try:
        proc.join(15)
        if proc.is_alive():
            raise TimeoutError(stage)
        assert proc.exitcode == 74, (stage, proc.exitcode)
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        proc.close()


def amounts(db, expected):
    rows = db.execute(SUMMARY).fetchall()
    assert rows == ([(1, len(expected), 100 * len(expected), list(expected))] if expected else [])
    assert db.execute(BALANCES).fetchall() == sorted(
        (m, 100 if m in expected else 0) for m in TIED)


def race(path, opts, observer):
    entered, release = Event(), Event()

    def hold(point, member):
        if (point, member) == ("ledger", "18"):
            entered.set()
            if not release.wait(7):
                raise TimeoutError("release")

    with (psycopg.connect(**opts) as a, psycopg.connect(**opts) as b,
          ThreadPoolExecutor(2) as pool):
        first = pool.submit(pay_round, path, a, BASE.scope, "review7", checkpoint=hold)
        try:
            assert entered.wait(4)
            second = pool.submit(pay_round, path, b, BASE.scope, "review7")
            deadline = time.monotonic() + 4
            while True:
                blocked = observer.execute("SELECT pg_blocking_pids(%s)",
                                           (b.info.backend_pid,)).fetchone()[0]
                if a.info.backend_pid in blocked:
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError("did not observe competing credit")
                time.sleep(0.01)
            amounts(observer, TIED[:3])
        finally:
            release.set()
        results = first.result(), second.result()
        assert sum(n for n, _ in results) == 3 and all(total == 6 for _, total in results)
    amounts(observer, TIED)


def late_collision(path, db, opts):
    # Inject a conflicting legacy writer AFTER our snapshot but BEFORE the seat is claimed.
    with psycopg.connect(**opts) as other:
        def occupy(point, member):
            if (point, member) == ("before", "18"):
                with other.transaction():
                    other.execute("INSERT INTO prize_account VALUES (7,'1',100)")
                    other.execute("INSERT INTO prize_credit VALUES (7,21,1,'1',4,4,100)")

        with refused("conflicting credit"):
            pay_round(path, db, BASE.scope, "review7", checkpoint=occupy)
        assert db.execute(SUMMARY).fetchall() == [(1, 4, 400, ["31", "22", "20", "1"])]
        with other.transaction():
            other.execute("DELETE FROM prize_credit WHERE member='1'")
            other.execute("DELETE FROM prize_account WHERE member='1'")
        amounts(db, TIED[:3])


def corrupt(path, db):
    # Isolated fault injection, not a production repair procedure.
    with db.transaction():
        db.execute("UPDATE prize_credit SET member='1' WHERE member='31'")
        db.execute("UPDATE prize_account SET member='1' WHERE member='31'")
    assert db.execute(SUMMARY).fetchall() == [(1, 3, 300, ["1", "22", "20"])]
    with refused("unexpected credit"):
        pay_round(path, db, BASE.scope, "review7")
    assert db.execute(SUMMARY).fetchall() == [(1, 3, 300, ["1", "22", "20"])]
    with db.transaction():
        db.execute("UPDATE prize_credit SET member='31' WHERE member='1'")
        db.execute("UPDATE prize_account SET member='31' WHERE member='1'")
    db.execute("UPDATE prize_credit SET points=99 WHERE member='31'")
    with refused("unexpected credit"):
        pay_round(path, db, BASE.scope, "review7")
    db.execute("UPDATE prize_credit SET points=100 WHERE member='31'")
    lost = db.execute("DELETE FROM prize_credit WHERE member='20' RETURNING *").fetchone()
    with refused("balance mismatch"):
        pay_round(path, db, BASE.scope, "review7")
    db.execute("INSERT INTO prize_credit VALUES (%s,%s,%s,%s,%s,%s,%s)", lost)
    saved = db.execute("SELECT manifest FROM prize_round").fetchone()[0]
    db.execute("UPDATE prize_round SET manifest='different'")
    with refused("different payout plan"):
        pay_round(path, db, BASE.scope, "review7")
    db.execute("UPDATE prize_round SET manifest=%s", (saved,))
    amounts(db, TIED[:3])


def roster_round(path, cmd, rule, minimum, eligible, request):
    """Fresh test database only. The real reviewer is authenticated upstream."""
    with write(path) as source:
        for seq, (member, points) in enumerate(SCORES, 1):
            score(source, rule.scope, seq, int(member), points)
        with refused("invalid manifest size or threshold"):
            seal_filtered(source, rule, len(SCORES), minimum, None)
        assert seal_filtered(source, rule, len(SCORES), minimum, eligible) == "sealed"
        assert seal_filtered(source, rule, len(SCORES), minimum, eligible[::-1]) == "replay"
        with refused("different closure"):
            seal_filtered(source, rule, len(SCORES), minimum, (*eligible, "55"))
        with refused("different closure"):
            seal(source, rule, len(SCORES))
        with refused("different closure"):
            seal_filtered(source, rule, len(SCORES), minimum + 1, eligible)
    proposal = prepare(path, cmd, rule.scope)
    with refused("decision differs"):
        approve(path, replace(proposal, candidates=(("55", 150),)), request, "ops2")
    assert approve(path, proposal, request, "ops2") == "approved"
    assert approve(path, proposal, request, "ops2") == "replay"
    return proposal


def filtered_payout(root, opts, db):
    path = root / "filtered.sqlite"
    other = root / "other.sqlite"
    rule = replace(RULE, tenant=8)
    empty = replace(rule, period=2)
    request = "members-1"
    scope = rule.scope
    setup(path)
    setup(other)
    db.execute("INSERT INTO prize_account(tenant,member) VALUES (8,'55'),(8,'10'),(8,'9'),(8,'11')")

    with isolated_server(*sys.argv[3:]) as raw:
        cmd = checked_client(raw)
        approved = roster_round(path, cmd, rule, 100, ELIGIBLE, request)
        assert members(approved.places()) == ("10", "9")
        with refused("not published"):
            pay_round(path, db, scope, request)
        _, names = keys(rule)
        cmd("SREM", names[2], "10")
        cmd("SADD", names[2], "55")
        with refused("ERR award eligibility mismatch"):
            publish(path, cmd, scope, request)
        assert cmd("SISMEMBER", names[2], "55") == 1
        assert cmd("DEL", names[2]) == 1
        with refused("ERR award snapshot count mismatch"):
            publish(path, cmd, scope, request)
        with refused("not published"):
            pay_round(path, db, scope, request)
        assert db.execute("SELECT count(*) FROM prize_round WHERE tenant=8").fetchone() == (0,)

        # Remove only this fixture's remaining keys to simulate total cache loss.
        assert cmd("DEL", *names) == 2
        assert members(publish(path, cmd, scope, request)[1]) == ("10", "9")
        assert set(cmd("SMEMBERS", names[2])) == set(ELIGIBLE)
        assert cmd("DEL", *names) == 3
        # A stale snapshot can carry the same request and winners but a different threshold.
        changed = roster_round(other, cmd, rule, 99, ELIGIBLE, request)
        assert changed.places() == approved.places() and changed.payload() != approved.payload()
        publish(other, cmd, scope, request)
        roster_round(path, cmd, empty, 100, (), "members-2")
        assert publish(path, cmd, empty.scope, "members-2")[1] == ()
    print("PASS filtered: unpublished, swapped and partial rosters blocked; full cache loss rebuilt 10,9")

    # The Redis process has exited. Only SQLite approval + release and the PG ledger remain.
    def unavailable(*_):
        raise AssertionError("published round must not query Redis")

    assert members(publish(path, unavailable, scope, request)[1]) == ("10", "9")
    with refused("approval required"):
        pay_round(path, db, scope, "members-2")
    crash(path, opts, "committed", "10", rule, request)
    credits = """SELECT member,seat,competition_rank,points FROM prize_credit
                 WHERE tenant=8 ORDER BY period,seat"""
    assert db.execute(credits).fetchall() == [("10", 1, 1, 100)]
    manifest = json.loads(db.execute("SELECT manifest FROM prize_round WHERE tenant=8").fetchone()[0])
    assert manifest == [request, "roster-v1:" + sha256(approved.payload().encode()).hexdigest(), 100]
    with refused("different payout plan"):
        pay_round(other, db, scope, request)
    with write(path) as source:
        source.execute("UPDATE eligibility SET member='55' WHERE member='9'")
    with refused("receipt mismatch"):
        pay_round(path, db, scope, request)
    assert db.execute(credits).fetchall() == [("10", 1, 1, 100)]
    with write(path) as source:
        source.execute("UPDATE eligibility SET member='9' WHERE member='55'")
    print("PASS filtered: exit after 10 credited; wrong request, changed threshold and wrong recipient blocked")

    barrier = Barrier(2, timeout=6)

    def resume():
        def both_pending(stage, member):
            if stage == "before":
                assert member == "9"
                barrier.wait()
        with psycopg.connect(**opts) as worker:
            return pay_round(path, worker, scope, request, checkpoint=both_pending)

    with ThreadPoolExecutor(2) as pool:
        workers = [pool.submit(resume) for _ in range(2)]
        assert sorted(f.result() for f in workers) == [(0, 2), (1, 2)]
    assert pay_round(path, db, scope, request) == (0, 2)
    assert pay_round(path, db, empty.scope, "members-2") == (0, 0)
    assert db.execute("SELECT count(*) FROM prize_round WHERE tenant=8").fetchone() == (2,)
    assert db.execute(credits).fetchall() == [("10", 1, 1, 100), ("9", 2, 1, 100)]
    balances = db.execute("SELECT member,balance FROM prize_account WHERE tenant=8 ORDER BY member").fetchall()
    assert balances == [("10", 100), ("11", 0), ("55", 0), ("9", 100)]
    print("PASS filtered: two workers added 1, replay added 0, empty approved roster paid 0")
    print("PASS filtered balances", balances)


def arrival_payout(root, opts, db):
    """A competing reconstruction with the same final scores must not redirect seat five."""
    path = root / "arrival.sqlite"
    changed = root / "different-order.sqlite"
    rule = replace(ARRIVAL_RULE, tenant=9)
    request = "first-five"
    db.execute("""INSERT INTO prize_account(tenant,member)
                  VALUES (9,'31'),(9,'22'),(9,'20'),(9,'18'),(9,'8'),(9,'9'),(9,'10')""")
    with isolated_server(*sys.argv[3:]) as cmd:
        swapped = EVENTS[:5] + (EVENTS[6], EVENTS[5], EVENTS[7])
        for ledger, events, fifth in ((path, EVENTS, "8"), (changed, swapped, "10")):
            proposal = alternate(ledger, cmd, events, rule)
            if ledger == path:
                accepted = proposal.payload().encode()
            assert approve(ledger, proposal, request, "operator") == "approved"
            with refused("not published"):
                pay_round(ledger, db, rule.scope, request)
            _, rows = publish(ledger, cmd, rule.scope, request)
            assert members(rows)[-1] == fifth
        assert cmd("DEL", rule.key) == 1

    credits = """SELECT member,seat,competition_rank,points FROM prize_credit
                 WHERE tenant=9 AND activity=41 AND period=1 ORDER BY seat"""
    crash(path, opts, "committed", "18", rule, request)
    before = db.execute(credits).fetchall()
    assert before == [(member, i, i, 100) for i, member in enumerate(WON[:4], 1)]
    manifest, = db.execute("SELECT manifest FROM prize_round WHERE tenant=9").fetchone()
    label, identity, points = json.loads(manifest)
    assert (label, points) == (request, 100)
    assert identity == "first-to-final-score-v1:" + sha256(accepted).hexdigest()
    with refused("different payout plan"):
        pay_round(changed, db, rule.scope, request)
    assert db.execute(credits).fetchall() == before

    ready = Barrier(2, timeout=6)

    def retry():
        def both_pending(stage, member):
            if stage == "before":
                assert member == "8"
                ready.wait()
        with psycopg.connect(**opts) as worker:
            return pay_round(path, worker, rule.scope, request, checkpoint=both_pending)

    with ThreadPoolExecutor(2) as pool:
        workers = [pool.submit(retry) for _ in range(2)]
        assert sorted(f.result() for f in workers) == [(0, 5), (1, 5)]
    assert pay_round(path, db, rule.scope, request) == (0, 5)
    assert db.execute(credits).fetchall() == before + [("8", 5, 5, 100)]
    balances = db.execute("SELECT member,balance FROM prize_account WHERE tenant=9 ORDER BY member").fetchall()
    assert balances == sorted([(member, 100) for member in WON] + [("9", 0), ("10", 0)])
    print("CHECK arrival exit74=4/400 changed_fifth=blocked two_workers_added=1 replay=0")
    print("CHECK arrival balances", balances)


def graded_payout(root, opts, db):
    rule = GradedRule(11, 21, 1, 3, 7, 3, 6, (300, 200, 100), 1100)
    for points in ((300, 200), (300, 200, True), (300, 200, 2**31)):
        try:
            replace(rule, points=points)
        except ValueError:
            continue
        raise AssertionError("invalid schedule accepted")
    request = "graded"
    path, changed = root / "graded.sqlite", root / "changed.sqlite"
    db.execute("""INSERT INTO prize_account(tenant,member)
                  SELECT 11, n::text FROM generate_series(1,7) AS t(n)""")
    with isolated_server(*sys.argv[3:]) as cmd:
        for ledger, policy in [(root / "short.sqlite", replace(rule, point_budget=1099)),
                               (path, rule), (changed, replace(rule, points=(250, 240, 120)))]:
            proposal = prepare_tiers(ledger, policy, cmd)
            if policy.point_budget == 1099:
                with refused("over point budget"):
                    approve(ledger, proposal, request, "operator")
                with refused("approval required"):
                    publish(ledger, cmd, policy.scope, request)
                continue
            assert approve(ledger, proposal, request, "operator") == "approved"
            publish(ledger, cmd, policy.scope, request)

    def balances():
        return [v for v, in db.execute("""SELECT balance FROM prize_account
                                         WHERE tenant=11 ORDER BY member""").fetchall()]

    crash(path, opts, "committed", "3", rule, request)
    assert balances() == [300, 300, 200, 0, 0, 0, 0]
    with refused("different payout plan"):
        pay_round(changed, db, rule.scope, request)
    assert pay_round(path, db, rule.scope, request) == (3, 6)
    assert pay_round(path, db, rule.scope, request) == (0, 6)
    assert balances() == [300, 300, 200, 100, 100, 100, 0]
    assert db.execute("""SELECT competition_rank, points FROM prize_credit
                         WHERE tenant=11 ORDER BY seat""").fetchall() == [
        (1, 300), (1, 300), (3, 200), (4, 100), (4, 100), (4, 100)]
    print("PASS graded: 1099 blocked, 800 committed, equal-total swap refused, +300, replay 0")


def prepare_tiers(ledger, policy, cmd):
    setup(ledger)
    with write(ledger) as source:
        for member, points in enumerate((100, 100, 90, 80, 80, 80, 70), 1):
            score(source, policy.scope, member, member, points)
        assert seal_tiers(source, policy, 7) == "sealed"
    return prepare(ledger, cmd, policy.scope)


def tier_payout(root, opts, db):
    rule = TierRule(10, 21, 1, 3, expected=7, tiers=3, budget=6)
    request = "tier-three"
    path = root / "tiers.sqlite"
    alternate_path = root / "other-tiers.sqlite"
    db.execute("""INSERT INTO prize_account(tenant,member)
                  SELECT 10, n::text FROM generate_series(1,7) AS t(n)""")
    with isolated_server(*sys.argv[3:]) as cmd:
        for ledger, policy in ((path, rule), (alternate_path, replace(rule, tiers=2))):
            proposal = prepare_tiers(ledger, policy, cmd)
            assert approve(ledger, proposal, request, "operator") == "approved"
            with refused("not published"):
                pay_round(ledger, db, policy.scope, request)
            assert cmd("DEL", policy.key) == 1
            _, rows = publish(ledger, cmd, policy.scope, request)
            assert len(rows) == (6 if policy.tiers == 3 else 3)

    # Stop after the first member of the third score tier commits.
    crash(path, opts, "committed", "6", rule, request)
    def credits():
        return db.execute("""SELECT member,competition_rank,points FROM prize_credit
                             WHERE tenant=10 ORDER BY seat""").fetchall()

    expected = [("2", 1, 100), ("1", 1, 100), ("3", 3, 100),
                ("6", 4, 100), ("5", 4, 100), ("4", 4, 100)]
    assert credits() == expected[:4]
    with refused("different payout plan"):
        pay_round(alternate_path, db, rule.scope, request)
    assert credits() == expected[:4]
    assert pay_round(path, db, rule.scope, request) == (2, 6)
    assert pay_round(path, db, rule.scope, request) == (0, 6)
    assert credits() == expected
    assert db.execute("""SELECT balance FROM prize_account WHERE tenant=10
                         ORDER BY member""").fetchall() == [(100,)] * 6 + [(0,)]
    print("PASS tiers: 400 committed, changed plan blocked, resumed 200, replay 0, total 600")


def verify(port, data, password):
    opts = dict(host="127.0.0.1", port=port, user="lab", password=password, dbname="postgres",
                connect_timeout=3, autocommit=True, options="-c statement_timeout=9000")
    path = data.parent / "source.sqlite"
    setup(path)
    with psycopg.connect(**opts) as db:
        assert Path(db.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        assert db.execute("SHOW server_version_num").fetchone()[0] == "170008"
        assert psycopg.__version__ == "3.3.2"
        db.execute(SCHEMA)
        archive = []
        with isolated_server(*sys.argv[3:]) as cmd:
            for rule, key, ids in [(BASE, "review7", TIED), (SECOND, "review8", FIXED)]:
                with write(path) as source:
                    feed(source, rule.scope)
                    seal(source, rule, FINAL)
                reviewed = prepare(path, cmd, rule.scope)
                archive.append((*rule.scope, key, "ops1", reviewed.payload()))
                assert approve(path, reviewed, key, "ops1") == "approved"
                with refused("not published"):
                    pay_round(path, db, rule.scope, key)
                _, rows = publish(path, cmd, rule.scope, key)
                assert members(rows) == ids
                assert cmd("DEL", rule.key) == 1
        with refused("approval required"):
            pay_round(path, db, BASE.scope, "review8")
        with write(path) as source:
            source.execute("UPDATE eligibility SET member='1' WHERE member='9'")
        with refused("receipt mismatch"):
            pay_round(path, db, BASE.scope, "review7")
        with write(path) as source:
            source.execute("UPDATE eligibility SET member='9' WHERE member='1'")
        try:
            pay_round(path, db, (7, 21, True), "review7")
        except ValueError as exc:
            assert str(exc) == "tenant, activity and period required"
        else:
            raise AssertionError("boolean period")
        with db.transaction():
            try:
                pay_round(path, db, BASE.scope, "review7")
            except ValueError as exc:
                assert str(exc) == "independent commits required"
            else:
                raise AssertionError("nested payout")
        assert db.execute("SELECT count(*) FROM prize_round").fetchone() == (0,)
        print("PASS unpublished, wrong approval, changed eligibility, boolean period and nested transaction blocked")
        with refused("missing account"):
            pay_round(path, db, BASE.scope, "review7")
        assert not db.execute(SUMMARY).fetchall()
        for member in TIED:
            db.execute("INSERT INTO prize_account(tenant,member) VALUES (7,%s)", (member,))
        for stage in ("ledger", "balance"):
            crash(path, opts, stage, "31")
            amounts(db, ())
        crash(path, opts, "committed", "20")
        amounts(db, TIED[:3])
        print("PASS missing account and two pre-commit exits: 0; after third commit: 3 credits / 300")
        # Simulate resuming a partial payout from an offline copy in the previous format.
        remove_guards_for_test(path)
        with refused("history upgrade required"):
            pay_round(path, db, BASE.scope, "review7")
        amounts(db, TIED[:3])
        assert install(path, archive=archive) == "installed"
        reject_import(path, 1, "review8")
        with refused("approval required"):
            pay_round(path, db, BASE.scope, "review8")
        amounts(db, TIED[:3])
        print("PASS old schema paused, upgrade and cross-period conflict check left 3 credits / 300 unchanged")
        corrupt(path, db)
        print("PASS same count and total but wrong recipient, wrong points, lost ledger and plan drift blocked")
        late_collision(path, db, opts)
        print("PASS unexpected member took seat 4 after audit; stopped without crediting member 18")
        race(path, opts, db)
        assert pay_round(path, db, BASE.scope, "review7") == (0, 6)
        print("PASS observed PostgreSQL lock wait; two workers added 3, replay added 0")
        crash(path, opts, "committed", "10", SECOND, "review8")
        assert db.execute(SUMMARY).fetchall()[-1] == (2, 5, 500, list(FIXED))
        assert pay_round(path, db, SECOND.scope, "review8") == (0, 5)
        print("PASS fixed five: exit after final commit, restart added 0")
        assert pay_round(path, db, BASE.scope, "review7") == (0, 6)
        totals = db.execute(SUMMARY).fetchall()
        balances = db.execute(BALANCES).fetchall()
        assert totals == [(1, 6, 600, list(TIED)), (2, 5, 500, list(FIXED))]
        assert balances == sorted([(member, 200) for member in FIXED] + [("9", 100)])
        print("PASS credits", totals)
        print("PASS balances", balances)
        filtered_payout(data.parent, opts, db)
        arrival_payout(data.parent, opts, db)
        tier_payout(data.parent, opts, db)
        graded_payout(data.parent, opts, db)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 5:
        raise SystemExit("run via verify.sh redis --wallet")
    signal.signal(signal.SIGTERM, interrupt)
    helper = Path(__file__).resolve().parents[1] / "postgres-shipment-check-not-valid/verify.py"
    spec = spec_from_file_location("local_pg_bootstrap", helper)
    bootstrap = module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.verify = verify
    bootstrap.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    print("PASS PostgreSQL 17.8 stopped, psycopg 3.3.2")
