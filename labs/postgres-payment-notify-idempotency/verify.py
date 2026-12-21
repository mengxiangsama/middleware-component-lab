#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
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

class AbortBeforeCommit(Exception):
    pass

def apply_callback(con, order_id, event_id, cents, currency):
    # Test fixture: one merchant, fixed invented provider, authenticated payload assumed.
    provider = "mock-pay"
    order = con.execute(
        "SELECT total_cents,currency,status FROM orders WHERE id=%s FOR UPDATE", (order_id,)
    ).fetchone()
    if order is None:
        return "unknown-order"

    payload = (order_id, cents, currency)
    event_key = (provider, event_id)
    lookup = ("SELECT order_id,cents,currency FROM inbox WHERE provider=%s AND event_id=%s")
    earlier = con.execute(lookup, event_key).fetchone()
    if earlier is not None:
        return "duplicate" if earlier == payload else "event-conflict"
    if order[:2] != (cents, currency):
        return "invalid-amount-or-currency"

    outcome = "accepted" if order[2] == "PENDING" else "manual-review"
    inserted = con.execute(
        "INSERT INTO inbox VALUES(%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT(provider,event_id) DO NOTHING RETURNING event_id",
        (*event_key, *payload, outcome),
    ).fetchone()
    if inserted is None:
        # Concurrent use of the same event ID on another order: read after the unique insert.
        earlier = con.execute(lookup, event_key).fetchone()
        assert earlier is not None
        return "duplicate" if earlier == payload else "event-conflict"

    if outcome == "accepted":
        row = con.execute(
            "UPDATE orders SET status='PAID' WHERE id=%s AND status='PENDING' RETURNING id",
            (order_id,),
        ).fetchone()
        assert row == (order_id,)
        con.execute("INSERT INTO fulfillment_outbox VALUES(%s,%s)", (order_id, event_id))
    return outcome

def run(config, data):
    with psycopg.connect(**config, autocommit=True) as setup:
        assert Path(setup.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = setup.execute("SHOW server_version").fetchone()[0]
        assert setup.info.server_version == 170008, version
        assert setup.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        setup.execute("""CREATE TABLE orders(
            id text PRIMARY KEY, total_cents bigint NOT NULL CHECK (total_cents > 0),
            currency text NOT NULL, status text NOT NULL CHECK (status IN ('PENDING','PAID','CLOSED')))""")
        setup.execute("""CREATE TABLE inbox(
            provider text NOT NULL, event_id text NOT NULL, order_id text NOT NULL REFERENCES orders,
            cents bigint NOT NULL, currency text NOT NULL, disposition text NOT NULL,
            PRIMARY KEY (provider,event_id))""")
        setup.execute("""CREATE TABLE fulfillment_outbox(
            order_id text PRIMARY KEY REFERENCES orders, event_id text NOT NULL)""")
        for key, status in (("A","PENDING"),("B","PENDING"),("C","CLOSED"),("D","PENDING")):
            setup.execute("INSERT INTO orders VALUES(%s,1990,'CNY',%s)", (key,status))

    def snapshot(observer, name):
        return observer.execute(
            "SELECT status,(SELECT count(*) FROM fulfillment_outbox WHERE order_id=o.id) "
            "FROM orders o WHERE id=%s", (name,)
        ).fetchone()

    def delivery(observer, order, first_event, second_event, expected_loser):
        ready = Queue()

        def compete():
            with psycopg.connect(**config, autocommit=True) as connection:
                connection.execute("SET statement_timeout='7s'")
                with connection.transaction():
                    ready.put(connection.info.backend_pid)
                    return apply_callback(connection, order, second_event, 1990, "CNY")

        with ThreadPoolExecutor(max_workers=1) as worker:
            with psycopg.connect(**config, autocommit=True) as first:
                with first.transaction():
                    assert apply_callback(first, order, first_event, 1990, "CNY") == "accepted"
                    f = worker.submit(compete)
                    competing_pid = ready.get(timeout=4)
                    deadline = time.monotonic() + 4
                    while first.info.backend_pid not in observer.execute(
                            "SELECT pg_blocking_pids(%s)", (competing_pid,)).fetchone()[0]:
                        if f.done() or time.monotonic() >= deadline:
                            raise AssertionError("second connection did not block")
                        time.sleep(0.02)
                    assert snapshot(observer, order) == ("PENDING", 0)
                assert f.result(timeout=6) == expected_loser
        assert snapshot(observer, order) == ("PAID", 1)

    with psycopg.connect(**config, autocommit=True) as observer:
        delivery(observer, "A", "event-1", "event-1", "duplicate")
        delivery(observer, "D", "event-4", "event-5", "manual-review")
        with observer.transaction():
            assert apply_callback(observer, "A", "event-1", 1991, "CNY") == "event-conflict"
            assert apply_callback(observer, "B", "event-1", 1990, "CNY") == "event-conflict"
            assert apply_callback(observer, "B", "wrong-cents", 1991, "CNY") == "invalid-amount-or-currency"
            assert apply_callback(observer, "B", "wrong-currency", 1990, "USD") == "invalid-amount-or-currency"
            assert apply_callback(observer, "C", "closed-order", 1990, "CNY") == "manual-review"
        assert snapshot(observer, "C") == ("CLOSED", 0)
        with psycopg.connect(**config, autocommit=True) as retryable:
            try:
                with retryable.transaction():
                    assert apply_callback(retryable, "B", "event-2", 1990, "CNY") == "accepted"
                    assert snapshot(observer, "B") == ("PENDING", 0)
                    raise AbortBeforeCommit()
            except AbortBeforeCommit:
                pass
        assert snapshot(observer, "B") == ("PENDING", 0)
        assert not observer.execute("SELECT 1 FROM inbox WHERE event_id='event-2'").fetchall()

        with observer.transaction():
            assert apply_callback(observer, "B", "event-2", 1990, "CNY") == "accepted"
        assert observer.execute("SELECT * FROM fulfillment_outbox ORDER BY order_id").fetchall() == [
            ("A","event-1"),("B","event-2"),("D","event-4")]
        assert observer.execute("SELECT event_id FROM inbox WHERE disposition='manual-review' "
                                "ORDER BY event_id").fetchall() == [("closed-order",),("event-5",)]
    print(f"PostgreSQL {version}; psycopg {psycopg.__version__}; duplicate=1 outbox/order; "
          "different event on paid order -> review, no second outbox; altered ID payload rejected; "
          "wrong amount/currency rejected; CLOSED intact; rollback kept PENDING/no inbox, retry emitted once")

def main(bin_root, mode=''):
    with TemporaryDirectory(prefix="postgres-payment-notify-") as tmp:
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
                config = dict(host="127.0.0.1", hostaddr="127.0.0.1", port=port,
                              dbname="postgres", user="lab", password=password, connect_timeout=3)
                run(config, data)
                if mode == "--trade":
                    from verify_trade import verify
                    verify(config, apply_callback)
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
    main(Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) > 2 else '')
