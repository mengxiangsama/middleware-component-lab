#!/usr/bin/env python3
"""PostgreSQL transaction example using synthetic balances in integer CNY cents."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
import os
from pathlib import Path
from queue import Queue
import secrets
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
import sys

import psycopg


DDL = """
CREATE TABLE account(
    promoter text PRIMARY KEY,
    pending bigint NOT NULL CHECK (pending >= 0),
    withdrawable bigint NOT NULL CHECK (withdrawable >= 0)
);
CREATE TABLE posting(
    promoter text NOT NULL REFERENCES account,
    operation text NOT NULL CHECK (operation IN ('EARN','RELEASE')),
    ref text NOT NULL,
    input_minor bigint NOT NULL CHECK (input_minor > 0),
    rate_bps integer NOT NULL CHECK (rate_bps BETWEEN 0 AND 10000),
    day_on date NOT NULL,
    PRIMARY KEY(promoter, operation, ref)
);
CREATE TABLE ledger(
    promoter text NOT NULL,
    operation text NOT NULL,
    ref text NOT NULL,
    leg text NOT NULL CHECK (leg IN ('pending','withdrawable')),
    before_minor bigint NOT NULL CHECK (before_minor >= 0),
    after_minor bigint NOT NULL CHECK (after_minor >= 0),
    PRIMARY KEY(promoter, operation, ref, leg),
    FOREIGN KEY(promoter, operation, ref) REFERENCES posting
);
"""


class InjectedFailure(Exception):
    pass


def post(conn, promoter, operation, ref, cents, rate_bps, day_on, *, fail=False):
    """Call in READ COMMITTED transaction; return conflict with unchanged data."""
    key = (promoter, operation, ref)
    payload = (cents, rate_bps, day_on)
    if (operation not in ("EARN", "RELEASE") or not ref or cents <= 0
            or not 0 <= rate_bps <= 10000 or (operation == "RELEASE" and rate_bps != 0)):
        raise ValueError("invalid posting")
    if conn.execute("""
        INSERT INTO posting VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT(promoter, operation, ref) DO NOTHING RETURNING ref
    """, (*key, *payload)).fetchone() is None:
        # Separate statement sees the winning commit after any unique-key wait.
        stored = conn.execute("""
            SELECT input_minor,rate_bps,day_on FROM posting
            WHERE promoter=%s AND operation=%s AND ref=%s
        """, key).fetchone()
        return "duplicate" if stored == payload else "payload-conflict"

    pending, available = conn.execute("""
        SELECT pending,withdrawable FROM account WHERE promoter=%s FOR NO KEY UPDATE
    """, (promoter,)).fetchone()

    def leg(name, before, after):
        conn.execute("INSERT INTO ledger VALUES (%s,%s,%s,%s,%s,%s)", (*key, name, before, after))

    if operation == "EARN":
        # Nonnegative integer input, floor to one cent per successful payment.
        next_pending = pending + cents * rate_bps // 10_000
        leg("pending", pending, next_pending)
        conn.execute("UPDATE account SET pending=%s WHERE promoter=%s", (next_pending, promoter))
    else:
        if pending < cents:
            raise ValueError("insufficient pending commission")
        leg("pending", pending, pending - cents)
        conn.execute("UPDATE account SET pending=%s WHERE promoter=%s", (pending - cents, promoter))
        if fail:
            raise InjectedFailure()
        leg("withdrawable", available, available + cents)
        conn.execute("UPDATE account SET withdrawable=%s WHERE promoter=%s",
                     (available + cents, promoter))
    return "posted"


def run(config, data):
    with psycopg.connect(**config, autocommit=True) as setup:
        assert Path(setup.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = setup.execute("SHOW server_version").fetchone()[0]
        assert setup.info.server_version == 170008, version
        assert setup.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        setup.execute(DDL)
        setup.execute("INSERT INTO account VALUES ('demo', 0, 0)")

    day_on = date(2026, 12, 8)
    first_payment = ("demo", "EARN", "p-a", 199, 100, day_on)
    second_payment = ("demo", "EARN", "p-b", 199, 100, day_on)
    # The event kind separates a raw reference reused by the settlement and payment.
    settlement = ("demo", "RELEASE", "p-a", 2, 0, day_on)

    def snapshot(conn):
        return conn.execute("""
            SELECT pending,withdrawable,
                   (SELECT count(*) FROM posting WHERE operation='RELEASE'),
                   (SELECT count(*) FROM ledger WHERE operation='RELEASE')
            FROM account WHERE promoter='demo'
        """).fetchone()

    with psycopg.connect(**config, autocommit=True) as observer:
        with observer.transaction():
            callbacks = [("delivery-1", first_payment), ("delivery-2", first_payment),
                         ("delivery-3", second_payment)]
            # Delivery IDs intentionally differ; post() is keyed by the business payment.
            assert [post(observer, *payload) for _delivery, payload in callbacks] == [
                "posted", "duplicate", "posted"]
        assert snapshot(observer) == (2, 0, 0, 0)

        with psycopg.connect(**config, autocommit=True) as failing:
            try:
                with failing.transaction():
                    post(failing, *settlement, fail=True)
            except InjectedFailure:
                pass
            else:
                raise AssertionError("failure not injected")
        assert snapshot(observer) == (2, 0, 0, 0)

        ready = Queue()

        def replay():
            with psycopg.connect(**config, autocommit=True) as contender:
                contender.execute("SET statement_timeout='7s'")
                with contender.transaction():
                    ready.put(contender.info.backend_pid)
                    return post(contender, *settlement)

        with ThreadPoolExecutor(max_workers=1) as threads:
            with psycopg.connect(**config, autocommit=True) as writer:
                with writer.transaction():
                    assert post(writer, *settlement) == "posted"
                    again = threads.submit(replay)
                    pid = ready.get(timeout=4)
                    until = time.monotonic() + 4
                    while writer.info.backend_pid not in observer.execute(
                            "SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]:
                        if again.done() or time.monotonic() >= until:
                            raise AssertionError("no observed concurrent wait")
                        time.sleep(0.02)
                    assert snapshot(observer) == (2, 0, 0, 0)
                assert again.result(timeout=5) == "duplicate"

        assert snapshot(observer) == (0, 2, 1, 2)
        with observer.transaction():
            assert post(observer, "demo", "RELEASE", "p-a", 1, 0, day_on) == "payload-conflict"
        assert snapshot(observer) == (0, 2, 1, 2)
        assert observer.execute("""
            SELECT leg,before_minor,after_minor FROM ledger
            WHERE operation='RELEASE' ORDER BY leg
        """).fetchall() == [("pending", 2, 0), ("withdrawable", 0, 2)]
        assert observer.execute("""
            SELECT sum(l.after_minor-l.before_minor)
            FROM ledger l JOIN posting p USING(promoter,operation,ref)
            WHERE p.promoter='demo' AND p.operation='EARN' AND l.leg='pending'
              AND p.day_on>=DATE '2026-12-01' AND p.day_on<DATE '2027-01-01'
        """).fetchone() == (2,)
        assert (199 + 199) * 100 // 10_000 == 3  # Wrong month-first control.
        # Distinct settlement references must still serialize on the balance row.
        observer.execute("INSERT INTO account VALUES ('demo-race', 2, 0)")
        start = Queue()

        def distinct_release():
            with psycopg.connect(**config, autocommit=True) as peer:
                peer.execute("SET statement_timeout='7s'")
                try:
                    with peer.transaction():
                        start.put(peer.info.backend_pid)
                        post(peer, "demo-race", "RELEASE", "release-b", 2, 0, day_on)
                except ValueError as error:
                    return str(error)
            return "unexpected-success"

        with ThreadPoolExecutor(max_workers=1) as threads:
            with psycopg.connect(**config, autocommit=True) as winner:
                with winner.transaction():
                    assert post(winner, "demo-race", "RELEASE", "release-a", 2, 0, day_on) == "posted"
                    other = threads.submit(distinct_release)
                    pid = start.get(timeout=4)
                    deadline = time.monotonic() + 4
                    while winner.info.backend_pid not in observer.execute(
                            "SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]:
                        if other.done() or time.monotonic() >= deadline:
                            raise AssertionError("no observed balance-row contention")
                        time.sleep(0.02)
                assert other.result(timeout=5) == "insufficient pending commission"
        assert observer.execute(
            "SELECT pending,withdrawable FROM account WHERE promoter='demo-race'"
        ).fetchone() == (0, 2)
        assert observer.execute(
            "SELECT ref FROM posting WHERE promoter='demo-race' ORDER BY ref"
        ).fetchall() == [("release-a",)]
    print(f"PostgreSQL {version}; psycopg {psycopg.__version__}; "
          "payments pending=2 cents, withdrawal=0; rollback=2/0, no legs; "
          "serialized replay=0/2 with 2 legs, changed payload rejected; "
          "distinct release also serialized; month=2 not 3")
def main(bin_root):
    with TemporaryDirectory(prefix="postgres-commission-") as tmp:
        root = Path(tmp)
        data = root / "data"
        pwfile = root / "password"
        password = secrets.token_urlsafe(24)
        with open(pwfile, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            out.write(password + "\n")
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = str(bin_root / "lib")
        subprocess.run([bin_root / "bin/initdb", "-D", data, "--auth-local=trust",
                        "--auth-host=scram-sha-256", "--pwfile", pwfile, "-U", "lab",
                        "--no-locale", "--encoding=UTF8"],
                       env=env, check=True, stdout=subprocess.DEVNULL, timeout=20)
        pwfile.unlink()
        with closing(socket.socket()) as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        with (root / "postgres.log").open("w+") as log:
            args = [bin_root / "bin/postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                    "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap"]
            proc = subprocess.Popen(args, env=env, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                            break
                    except OSError:
                        time.sleep(0.07)
                else:
                    raise RuntimeError("local isolated PostgreSQL did not start")
                run(dict(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                         password=password, connect_timeout=3), data)
            except Exception:
                log.seek(0)
                print(log.read()[-3000:], file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
    print(f"temp_removed={not root.exists()}")

def stop(*_):
    raise SystemExit("interrupted")

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    main(Path(sys.argv[1]).resolve())
