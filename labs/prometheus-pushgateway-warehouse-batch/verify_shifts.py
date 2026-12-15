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


def next_scrapes(prom):
    # Wait for scrapes started after the write, including a new rules evaluation.
    since = time.time()
    wait_for(lambda: values(prom, f"timestamp({LEDGER_UP})").get(None, 0) > since + 1, True)
    wait_for(lambda: values(prom, f'timestamp({COUNTS}{{state="overdue"}})').get(A, 0) > since + 1, True)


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
        future = now + timedelta(hours=1)
        window = (now - timedelta(hours=2), now + timedelta(hours=2))
        # A separate release manifest. Never derive the expectations by reading shift_plan.
        grace = timedelta(minutes=5)
        expected = {
            A: [(early, early + grace, 21), (latest, latest + grace, 22), (future, future + grace, 23)],
            B: [(early, early + grace, 31), (latest, latest + grace, 32)],
        }

        def plan(cur, wh, start, revision):
            cur.execute("INSERT INTO shift_plan VALUES (%s,%s,%s,%s)",
                        (wh, start, start + timedelta(minutes=5), revision))

        for row in [(A, early, 21), (A, latest, 22), (A, future, 23), (B, latest, 32)]:
            plan(sql, *row)
        with closing(pymysql.connect(**dict(cfg, database="shift_ledger", autocommit=False))) as db, \
                db.cursor() as out, exporter(reader, *window, expected) as port:
            for warehouse, revision, count in [(A, 22, 0), (B, 32, 3)]:
                assert ledger.publish(out, (warehouse, latest, revision), count) == "created"
            db.commit()
            completed = int(time.time())
            sql.execute("SELECT warehouse,unmatched_count FROM shift_receipt WHERE shift_start=%s", (latest,))
            latest_values = dict(sql.fetchall())
            assert latest_values == {A: 0, B: 3}
            gateway_port, prom = ports()
            for name in ("freshness.yml", "shift-rules.yml"):
                shutil.copyfile(LAB / name, work / name)
            config = (LAB / "prometheus-shifts.yml").read_text()
            assert config.count("127.0.0.1:9091") == config.count("127.0.0.1:9108") == 1
            config = config.replace("127.0.0.1:9091", "127.0.0.1:GATEWAY")
            config = config.replace("127.0.0.1:9108", f"127.0.0.1:{port}")
            config = config.replace("127.0.0.1:GATEWAY", f"127.0.0.1:{gateway_port}")
            (work / "prometheus.yml").write_text(config)
            with service(prometheus, prom, work, "--config.file=prometheus.yml", "--storage.tsdb.path=data"):
                with service(gateway, gateway_port, work):
                    for wh, unmatched in latest_values.items():
                        publish(gateway_port, wh, unmatched, completed)
                    check(prom, latest_values, ({A: 1}, {A: 1}, {A: 1}), {(MISSING, A), (INVALID, B)})
                    print("PASS latest 0/3; Shanghai reported=1 overdue=1 pending=1; Beijing plan incomplete")

                    # Match the number of slots but substitute a different start. Still invalid.
                    wrong = early + timedelta(minutes=1)
                    plan(sql, B, wrong, 31)
                    next_scrapes(prom)
                    check(prom, latest_values, ({A: 1}, {A: 1}, {A: 1}), {(MISSING, A), (INVALID, B)})
                    sql.execute("UPDATE shift_plan SET shift_start=%s, due_at=%s "
                                "WHERE warehouse=%s AND shift_start=%s",
                                (early, early + 2 * grace, B, wrong))
                    assert sql.rowcount == 1
                    next_scrapes(prom)
                    check(prom, latest_values, ({A: 1}, {A: 1}, {A: 1}), {(MISSING, A), (INVALID, B)})
                    sql.execute("UPDATE shift_plan SET due_at=%s, input_revision=99 "
                                "WHERE warehouse=%s AND shift_start=%s", (early + grace, B, early))
                    assert sql.rowcount == 1
                    next_scrapes(prom)
                    check(prom, latest_values, ({A: 1}, {A: 1}, {A: 1}), {(MISSING, A), (INVALID, B)})
                    out.execute("UPDATE shift_plan SET input_revision=31 WHERE warehouse=%s AND shift_start=%s",
                                (B, early))
                    assert out.rowcount == 1
                    assert ledger.publish(out, (B, early, 31), 0) == "created"
                    db.commit()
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
                    assert ledger.publish(out, first, 7) == "replay"
                    assert ledger.publish(out, first, 9) == "conflict"
                    db.commit()
                    recovered = ({A: 2, B: 2}, {A: 0, B: 0}, {A: 1, B: 0})
                    check(prom, latest_values, recovered, set())
                    sql.execute("SELECT shift_start,unmatched_count FROM shift_receipt "
                                "WHERE warehouse=%s ORDER BY shift_start", (A,))
                    assert sql.fetchall() == ((early, 7), (latest, 0))
                    print("PASS commit clears overdue; replay and conflict preserve earlier 7, latest 0, pending 1")

                    sql.execute("REVOKE SELECT ON shift_ledger.shift_receipt FROM 'shift_reader'@'localhost'")
                    try:
                        assert request(port, "GET", "/metrics")[0] == 503
                        check(prom, latest_values, ({}, {}, {}), {(UNKNOWN, None)}, ledger_up=0)
                    finally:
                        sql.execute(grant)
                    check(prom, latest_values, recovered, set())
                    print("PASS ledger SELECT revoked: HTTP 503, coverage unknown, latest still 0/3; grant restores counts")

                check(prom, {}, recovered, {(DOWN, None)}, gateway_up=0)
                print("PASS gateway stopped: latest hidden, committed shift counts still available")


if __name__ == "__main__":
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
