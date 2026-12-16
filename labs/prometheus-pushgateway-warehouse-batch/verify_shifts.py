"""Verify a recent batch result beside a separately scraped, committed shift ledger."""
from contextlib import closing
from datetime import timedelta
import importlib.util
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pymysql

from shift_exporter import exporter
from verify import expect, request
from verify_freshness import (A, B, CURRENT, DOWN, UP, api, ports, publish, service,
                              values, wait_for)

LAB = Path(__file__).resolve().parent
LEDGER = LAB.parent / "mysql-shipment-shift-coverage"
spec = importlib.util.spec_from_file_location("shift_fixture", LEDGER / "verify.py")
ledger = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger)
LEDGER_UP = 'up{job="shift_ledger"}'
COUNTS = "shipment_reconcile:shift_count"
MISSING = "ReconciliationShiftOverdue"
INVALID = "ReconciliationPlanMismatch"
UNKNOWN = "ReconciliationLedgerUnavailable"


def check(prom, current, counts, alerts, *, ledger_up=1, gateway_up=1):
    def snapshot():
        states = ("reported", "overdue", "pending")
        actual = tuple(values(prom, COUNTS + '{state="' + state + '"}') for state in states)
        active = {(a["labels"]["alertname"], a["labels"].get("warehouse"), a["state"])
                  for a in api(prom, "alerts")["alerts"]}
        return (values(prom, UP), values(prom, LEDGER_UP), values(prom, CURRENT), actual, active)

    wait_for(snapshot, ({None: gateway_up}, {None: ledger_up}, current, counts,
                        {(name, wh, "firing") for name, wh in alerts}))


def check_due(prom, reported, unmatched):
    wait_for(lambda: (values(prom, "shipment_reconcile:due_reported"),
                      values(prom, "shipment_reconcile:due_unmatched")), (reported, unmatched))


def next_scrapes(prom):
    # Wait for scrapes started after the write, including a new rules evaluation.
    since = time.time()
    wait_for(lambda: values(prom, f"timestamp({LEDGER_UP})").get(None, 0) > since + 1, True)
    wait_for(lambda: values(prom, f'timestamp({COUNTS}{{state="overdue"}})').get(A, 0) > since + 1, True)


def configure(work, port):
    gateway_port, prom = ports()
    for name in ("freshness.yml", "shift-rules.yml"):
        shutil.copyfile(LAB / name, work / name)
    config = (LAB / "prometheus-shifts.yml").read_text()
    assert config.count("127.0.0.1:9091") == config.count("127.0.0.1:9108") == 1
    config = config.replace("127.0.0.1:9091", "127.0.0.1:GATEWAY")
    config = config.replace("127.0.0.1:9108", f"127.0.0.1:{port}")
    config = config.replace("127.0.0.1:GATEWAY", f"127.0.0.1:{gateway_port}")
    (work / "prometheus.yml").write_text(config)
    return gateway_port, prom


def exercise(cfg, data, gateway, prometheus, work):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as sql:
        sql.execute("SELECT VERSION(), @@datadir, UTC_TIMESTAMP(6)")
        version, directory, now = sql.fetchone()
        assert version == "8.0.46" and Path(directory) == data
        sql.execute("CREATE DATABASE shift_ledger")
        sql.execute("USE shift_ledger")
        for statement in (LEDGER / "schema.sql").read_text().split(";"):
            if statement.strip():
                sql.execute(statement)
        # Bind the scrape to this disposable server and to a SELECT-only database user.
        reader = dict(cfg, database="shift_ledger", user="shift_reader",
                      password=secrets.token_hex(24), read_timeout=1)
        sql.execute("CREATE USER 'shift_reader'@'localhost' IDENTIFIED BY %s", (reader["password"],))
        grant = "GRANT SELECT ON shift_ledger.shift_receipt TO 'shift_reader'@'localhost'"
        sql.execute("GRANT SELECT ON shift_ledger.shift_plan TO 'shift_reader'@'localhost'")
        sql.execute(grant)

        early = now - timedelta(hours=1)
        latest = now - timedelta(minutes=10)
        # Shanghai's earlier shift has the later deadline. The open shift can report early.
        early_deadline = now - timedelta(minutes=2)
        pending = now - timedelta(minutes=1)
        window = (now - timedelta(hours=2), now + timedelta(hours=2))
        # A separate release manifest. Never derive the expectations by reading shift_plan.
        grace = timedelta(minutes=5)
        expected = {
            A: [(early, early_deadline, 21), (latest, latest + grace, 22), (pending, pending + grace, 23)],
            B: [(early, early + grace, 31), (latest, latest + grace, 32)],
        }

        def plan(cur, wh, start, revision, deadline=None):
            cur.execute("INSERT INTO shift_plan VALUES (%s,%s,%s,%s)",
                        (wh, start, deadline or start + grace, revision))

        for row in [(A, early, 21, early_deadline), (A, latest, 22), (A, pending, 23), (B, early, 31)]:
            plan(sql, *row)
        with closing(pymysql.connect(**dict(cfg, database="shift_ledger", autocommit=False))) as db, \
                db.cursor() as out, exporter(reader, *window, expected) as port:

            def receipts(start):
                sql.execute("SELECT warehouse,unmatched_count FROM shift_receipt WHERE shift_start=%s", (start,))
                return dict(sql.fetchall())

            assert ledger.publish(out, (A, latest, 22), 0) == "created"
            assert ledger.publish(out, (B, early, 31), 0) == "created"
            db.commit()
            initial_time = int(time.time())
            completed = {A: initial_time}
            initial = receipts(latest) | receipts(early)
            assert initial == {A: 0, B: 0}
            gateway_port, prom = configure(work, port)
            with service(prometheus, prom, work, "--config.file=prometheus.yml", "--storage.tsdb.path=data"):
                with service(gateway, gateway_port, work):
                    for wh, unmatched in initial.items():
                        publish(gateway_port, wh, unmatched, initial_time)

                    def invalid_plan():
                        check(prom, initial, ({A: 1}, {A: 1}, {A: 1}), {(MISSING, A), (INVALID, B)})
                        check_due(prom, {A: 1}, {A: 0})

                    invalid_plan()
                    print("PASS pushed 0/0; Shanghai reported=1 overdue=1 pending=1; Beijing plan incomplete")

                    # Match the number of slots but substitute a different start. Still invalid.
                    wrong = latest + timedelta(minutes=1)
                    plan(sql, B, wrong, 32)
                    next_scrapes(prom)
                    invalid_plan()
                    sql.execute("UPDATE shift_plan SET shift_start=%s, due_at=%s "
                                "WHERE warehouse=%s AND shift_start=%s",
                                (latest, latest + 2 * grace, B, wrong))
                    assert sql.rowcount == 1
                    next_scrapes(prom)
                    invalid_plan()
                    sql.execute("UPDATE shift_plan SET due_at=%s, input_revision=99 "
                                "WHERE warehouse=%s AND shift_start=%s", (latest + grace, B, latest))
                    assert sql.rowcount == 1
                    next_scrapes(prom)
                    invalid_plan()
                    sql.execute("UPDATE shift_plan SET input_revision=32 WHERE warehouse=%s AND shift_start=%s",
                                (B, latest))
                    assert sql.rowcount == 1

                    def missing_latest():
                        check(prom, initial, ({A: 1, B: 1}, {A: 1, B: 1}, {A: 1, B: 0}),
                              {(MISSING, A), (MISSING, B)})
                        check_due(prom, {A: 1, B: 0}, {A: 0})

                    missing_latest()
                    assert ledger.publish(out, (B, latest, 32), 3) == "created"
                    next_scrapes(prom)
                    missing_latest()
                    db.rollback()
                    next_scrapes(prom)
                    missing_latest()
                    assert ledger.publish(out, (B, latest, 32), 3) == "created"
                    db.commit()
                    completed[B] = int(time.time())
                    latest_values = receipts(latest)
                    assert latest_values == {A: 0, B: 3}
                    reported = {A: 1, B: 1}
                    check_due(prom, reported, latest_values)
                    assert values(prom, CURRENT) == initial
                    print("PASS Beijing due missing through rollback, no previous zero; commit shows 3 before PUT")
                    publish(gateway_port, B, latest_values[B], completed[B])
                    missing = ({A: 1, B: 2}, {A: 1, B: 0}, {A: 1, B: 0})
                    check(prom, latest_values, missing, {(MISSING, A)})
                    print("PASS wrong start, deadline or revision invalidates Beijing only; repair leaves Shanghai overdue")

                    plan(sql, "extra", early, 41)
                    check(prom, latest_values, missing, {(MISSING, A), ("ReconciliationUnlistedWarehouse", None)})
                    assert values(prom, "shipment_shift_unexpected_warehouses") == {None: 1}
                    sql.execute("DELETE FROM shift_plan WHERE warehouse='extra' AND shift_start=%s", (early,))
                    assert sql.rowcount == 1
                    check(prom, latest_values, missing, {(MISSING, A)})
                    print("PASS unlisted warehouse alerted separately; both expected warehouses remain visible")

                    first = (A, early, 21)
                    assert ledger.publish(out, first, 7) == "created"
                    next_scrapes(prom)
                    check(prom, latest_values, missing, {(MISSING, A)})
                    db.rollback()
                    next_scrapes(prom)
                    check(prom, latest_values, missing, {(MISSING, A)})
                    print("PASS uncommitted backfill and rollback both leave the earlier shift alert firing")

                    assert ledger.publish(out, first, 7) == "created"
                    db.commit()
                    backfilled = int(time.time())
                    assert ledger.publish(out, first, 7) == "replay"
                    assert ledger.publish(out, first, 9) == "conflict"
                    db.commit()
                    recovered = ({A: 2, B: 2}, {A: 0, B: 0}, {A: 1, B: 0})
                    check(prom, latest_values, recovered, set())
                    sql.execute("SELECT shift_start,unmatched_count FROM shift_receipt "
                                "WHERE warehouse=%s ORDER BY shift_start", (A,))
                    assert sql.fetchall() == ((early, 7), (latest, 0))
                    print("PASS commit clears overdue; replay and conflict preserve earlier 7, latest 0, pending 1")

                    # Negative control: two old results overwrite both fresh Pushgateway groups.
                    older = receipts(early)
                    assert older == {A: 7, B: 0}
                    publish(gateway_port, A, older[A], backfilled)
                    publish(gateway_port, B, older[B], initial_time)
                    next_scrapes(prom)
                    check(prom, older, recovered, set())
                    check_due(prom, reported, latest_values)
                    print("PASS late PUT: fresh push 7/0, due 0/3 by shift start despite reversed Shanghai deadlines")
                    for wh, count in latest_values.items():
                        publish(gateway_port, wh, count, completed[wh])
                    check(prom, latest_values, recovered, set())

                    sql.execute("REVOKE SELECT ON shift_ledger.shift_receipt FROM 'shift_reader'@'localhost'")
                    try:
                        assert request(port, "GET", "/metrics")[0] == 503
                        check(prom, latest_values, ({}, {}, {}), {(UNKNOWN, None)}, ledger_up=0)
                        check_due(prom, {}, {})
                    finally:
                        sql.execute(grant)
                    check(prom, latest_values, recovered, set())
                    check_due(prom, reported, latest_values)
                    print("PASS ledger SELECT revoked: HTTP 503, coverage unknown, latest still 0/3; grant restores counts")

                check(prom, {}, recovered, {(DOWN, None)}, gateway_up=0)
                check_due(prom, reported, latest_values)
                print("PASS gateway stopped: latest hidden, committed shift counts still available")
                assert ledger.publish(out, (A, pending, 23), 9) == "created"
                db.commit()
                check(prom, {}, ({A: 3, B: 2}, {A: 0, B: 0}, {A: 0, B: 0}), {(DOWN, None)}, gateway_up=0)
                check_due(prom, reported, latest_values)
                print("PASS early receipt 9 counted as reported, due remains 0/3 with gateway down")

        # Narrow the window to the open Shanghai shift and one out-of-range Beijing receipt.
        limit_slot = now - timedelta(seconds=30)
        plan(sql, B, limit_slot, 33, now)
        assert ledger.publish(sql, (B, limit_slot, 33), 2**53 + 1) == "created"
        bounds = {A: [(pending, pending + grace, 23)], B: [(limit_slot, now, 33)]}
        with exporter(reader, pending, window[1], bounds) as port:
            status, body = request(port, "GET", "/metrics")
            assert status == 200
            assert f'shipment_shift_plan_valid{{warehouse="{A}"}} 1' in body
            assert f'shipment_shift_plan_valid{{warehouse="{B}"}} 1' in body
            due_lines = [line for line in body.splitlines() if line.startswith("shipment_shift_due_")]
            assert due_lines == [f'shipment_shift_due_reported{{warehouse="{B}"}} 1']
            print("PASS exporter: no due shift omitted, oversized BIGINT reported without a rounded count")


def run_lab(exercise):
    if not __debug__:
        raise RuntimeError("assertions required")
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, ledger.fixture.interrupt)
    mysql, base, library, gateway, prometheus = (Path(p).resolve(strict=True) for p in sys.argv[1:])
    for binary, version in [(gateway, "1.11.4"), (prometheus, "3.16.0")]:
        info = subprocess.check_output([str(binary), "--version"], stderr=subprocess.STDOUT,
                                       text=True, timeout=5).splitlines()[0]
        expect(info.split()[2], version, binary.name)
    with TemporaryDirectory(prefix="mcl-shift-monitor-") as directory:
        ledger.fixture.main(mysql, base, library, exercise=lambda cfg, data:
                            exercise(cfg, data, gateway, prometheus, Path(directory)))


if __name__ == "__main__":
    run_lab(exercise)
