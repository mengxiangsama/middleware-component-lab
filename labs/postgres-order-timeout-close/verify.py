#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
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

HERE = Path(__file__).resolve().parent
CLOSE = (HERE / "close.sql").read_text()
SCAN = (HERE / "scan.sql").read_text()
CREATED = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)
AS_OF = CREATED + timedelta(minutes=30)

def run(config, data):
    with psycopg.connect(**config, autocommit=True) as setup:
        assert Path(setup.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = setup.execute("SHOW server_version").fetchone()[0]
        assert setup.info.server_version == 170008, version
        assert setup.execute("SHOW transaction_isolation").fetchone()[0] == "read committed"
        setup.execute((HERE / "schema.sql").read_text())
        for name in ("paid-first", "close-first", "rollback", "future"):
            setup.execute("INSERT INTO inventory VALUES (%s,7)", (name,))
            begins = CREATED + (timedelta(minutes=10) if name == "future" else timedelta())
            setup.execute("INSERT INTO orders VALUES (%s,'PENDING',%s,%s,%s,3)",
                          (name, begins, begins + timedelta(minutes=30), name))

    def close(con, name):
        return con.execute(CLOSE, {"order_id": name, "as_of": AS_OF}).fetchone()

    def pay(con, name):
        # Stands for a local transition only, not a real payment API or callback.
        return con.execute("UPDATE orders SET status='PAID' WHERE id=%s AND status='PENDING' RETURNING id",
                           (name,)).fetchone()

    def scan(con, when):
        return [name for name, in con.execute(SCAN, {"as_of": when}).fetchall()]

    def snapshot(con, name):
        return con.execute("SELECT status, available FROM orders JOIN inventory USING (sku) WHERE id=%s",
                           (name,)).fetchone()

    def race(name, first, second, winner_result):
        pending = Queue()
        def loser():
            with psycopg.connect(**config, autocommit=True) as con:
                con.execute("SET statement_timeout='7s'")
                pending.put(con.info.backend_pid)
                return second(con, name)

        with ThreadPoolExecutor(max_workers=1) as worker:
            with psycopg.connect(**config, autocommit=True) as winner:
                with winner.transaction():
                    assert first(winner, name) == winner_result
                    attempted = worker.submit(loser)
                    pid = pending.get(timeout=4)
                    start = time.monotonic()
                    while True:
                        waiting = observer.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]
                        if winner.info.backend_pid in waiting:
                            break
                        if attempted.done() or time.monotonic() - start > 4:
                            raise AssertionError(f"competing transaction not blocked: {name}")
                        time.sleep(0.02)
                    assert snapshot(observer, name) == ("PENDING", 7)
                assert attempted.result(timeout=5) is None

    with psycopg.connect(**config, autocommit=True) as observer:
        assert scan(observer, AS_OF - timedelta(microseconds=1)) == []
        assert scan(observer, AS_OF) == ["close-first", "paid-first", "rollback"]
        assert close(observer, "future") is None
        race("paid-first", pay, close, ("paid-first",))
        assert snapshot(observer, "paid-first") == ("PAID", 7)

        race("close-first", close, pay, (10,))
        assert close(observer, "close-first") is None
        assert snapshot(observer, "close-first") == ("CLOSED", 10)

        with psycopg.connect(**config) as tentative:
            assert close(tentative, "rollback") == (10,)
            assert snapshot(observer, "rollback") == ("PENDING", 7)
            tentative.rollback()
        assert snapshot(observer, "rollback") == ("PENDING", 7)
        assert scan(observer, AS_OF) == ["rollback"]
        assert close(observer, "rollback") == (10,)
        assert scan(observer, AS_OF) == []
        assert snapshot(observer, "future") == ("PENDING", 7)
    print(f"PostgreSQL {version} / psycopg {psycopg.__version__}: 30min edge visible; "
          "payment-first PAID/stock7; close-first CLOSED/stock10 once; "
          "both competing updates blocked and returned no row; rollback kept PENDING/stock7, retry released once; "
          "future PENDING/stock7")

def main(bin_root, mode=None, *, exercise=run):
    with TemporaryDirectory(prefix="postgres-order-timeout-") as tmp:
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
                config = dict(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                              password=password, connect_timeout=3)
                exercise(config, data)
                if mode == "--paging":
                    from verify_paging import check_paging
                    check_paging(config)
                elif mode == "--multi":
                    from verify_multi import check_multi
                    check_multi(config)
                elif mode == "--deadlock":
                    from verify_deadlock import check_deadlock
                    check_deadlock(config)
                elif mode == "--receipt":
                    from verify_receipt import check_receipt
                    check_receipt(config)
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
    if not __debug__ or sys.argv[2:] not in ([], ["--paging"], ["--multi"], ["--deadlock"], ["--receipt"]):
        raise SystemExit("enable assertions, then use verify.py SERVER [--paging|--multi|--deadlock|--receipt]")
    main(Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) == 3 else None)
