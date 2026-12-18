"""Exercise real ranking, durable eligibility and an independent PostgreSQL awards wallet."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from importlib.util import module_from_spec, spec_from_file_location
from multiprocessing import get_context
import os
from pathlib import Path
import signal
import sys
from threading import Event
import time

import psycopg

from award import Rejected
from settlement import approve, prepare, publish, seal, setup, write
from verify import interrupt, isolated_server
from verify_award import BASE, FIXED, TIED, members
from verify_settlement import FINAL, feed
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
        with isolated_server(*sys.argv[3:]) as cmd:
            for rule, key, ids in [(BASE, "review7", TIED), (SECOND, "review8", FIXED)]:
                with write(path) as source:
                    feed(source, rule.scope)
                    seal(source, rule, FINAL)
                approve(path, prepare(path, cmd, rule.scope), key, "ops1")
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
