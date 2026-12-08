"""Only synthetic shipment receipts; Redis for delivery, PostgreSQL for authority."""
from contextlib import ExitStack, contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import psycopg
from psycopg.pq import TransactionStatus

HERE = Path(__file__).resolve().parent
LABS = HERE.parent


def load_file(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lease = load_file("local_lease", LABS / "postgres-shipment-lease-claim/verify.py")
ACK_SCRIPT = (LABS / "redis-stream-owner-ack-guard/ack.lua").read_text()
STREAM = "lab:shipment"
GROUP = "dispatch"
# Unlike queue-wide SQL, messages are bound to exactly one previously created task.
CLAIM_ONE = """
UPDATE job SET status='RUNNING', epoch=epoch+1,
               lease_until=%(now)s::timestamptz + INTERVAL '1 minute'
WHERE id=%(task)s AND (status='READY' OR
    (status='RUNNING' AND lease_until<=%(now)s::timestamptz))
RETURNING id,epoch
"""


@contextmanager
def redis_lab(server_bin, cli_bin, working):
    with TemporaryDirectory(prefix="redis-data-", dir=working) as folder:
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        with (Path(folder) / "redis.log").open("w+") as log:
            proc = subprocess.Popen([str(server_bin), "--bind", "127.0.0.1", "--port", str(port),
                                     "--protected-mode", "yes", "--dir", folder,
                                     "--save", "", "--appendonly", "no"], stdout=log, stderr=log)

            def invoke(mode, *args):
                return subprocess.check_output([str(cli_bin), mode, "-h", "127.0.0.1",
                                                "-p", str(port), *args], text=True, timeout=4)

            def redis(*args):
                return json.loads(invoke("--json", *args))

            try:
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=.15):
                            break
                    except OSError:
                        time.sleep(.025)
                else:
                    raise RuntimeError("owned Redis did not start")
                identity = invoke("--raw", "INFO", "server").splitlines()
                assert "redis_version:7.4.12" in identity and f"process_id:{proc.pid}" in identity
                assert redis("PING") == "PONG"
                yield redis
            except Exception:
                log.seek(0)
                print(log.read()[-2600:], file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(6)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(3)


def exercise(port, data, password, redis):
    opts = dict(host="127.0.0.1", port=port, user="lab", password=password, dbname="postgres",
                connect_timeout=3, options="-c statement_timeout=3000")
    with ExitStack() as stack:
        panel, a, b, c = [stack.enter_context(psycopg.connect(**opts, autocommit=True))
                           for _ in range(4)]
        assert Path(panel.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = panel.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        panel.execute(lease.SCHEMA)
        panel.execute("""CREATE TABLE shipment_receipt (
                         task_id text PRIMARY KEY REFERENCES job(id),
                         epoch bigint NOT NULL, units integer NOT NULL CHECK (units>0))""")
        panel.execute("INSERT INTO job(id,priority) VALUES ('SHIP-42',5),('UNRELATED',99)")
        assert redis("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"

        def pending(event):
            return redis("XPENDING", STREAM, GROUP, event, event, "1")

        def token(event, owner, count, task):
            row, = pending(event)
            assert (row[0], row[1], row[3]) == (event, owner, count), row
            return event, owner, str(count), task

        def guarded_ack(delivery):
            event, owner, count, _task = delivery
            return redis("EVAL", ACK_SCRIPT, "1", STREAM, GROUP, event, owner, count)

        def fresh(worker, task):
            event = redis("XADD", STREAM, "*", "job", task)
            payload = redis("XREADGROUP", "GROUP", GROUP, worker, "COUNT", "1", "STREAMS", STREAM, ">")
            entries = payload[STREAM] if isinstance(payload, dict) else dict(payload)[STREAM]
            assert entries == [[event, ["job", task]]], entries
            return token(event, worker, 1, task)

        def reclaim(old, worker, task, count):
            # Use zero only to control test ordering. Production needs a chosen idle threshold.
            event = old[0]
            batches = redis("XAUTOCLAIM", STREAM, GROUP, worker, "0", "0-0", "COUNT", "1")[1]
            assert batches == [[event, ["job", task]]], batches
            return token(event, worker, count, task)

        def claim(conn, task, now):
            return conn.execute(CLAIM_ONE, {"task": task, "now": lease.at(now)}).fetchone()

        def write_receipt(conn, job, now, units):
            # Caller supplies a PostgreSQL transaction; job transition and receipt are atomic.
            moved = conn.execute(lease.COMPLETE, (*job, lease.at(now))).fetchone()
            if moved is None:
                return False
            conn.execute("INSERT INTO shipment_receipt VALUES (%s,%s,%s)", (*job, units))
            return True

        def durable_receipt(conn, task):
            return conn.execute("""SELECT r.epoch,r.units FROM job j JOIN shipment_receipt r
                ON r.task_id=j.id AND r.epoch=j.epoch WHERE j.id=%s AND j.status='DONE'""", (task,)).fetchone()

        def ack_after_db(conn, delivery):
            if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
                raise ValueError("ACK requires a separate autocommit read outside any transaction")
            if durable_receipt(conn, delivery[3]) is None:
                return 0
            return guarded_ack(delivery)

        t = "SHIP-42"
        delivery_a = fresh("a", t)
        attempt_a = claim(a, t, "08:00:00")
        assert attempt_a == (t, 1)
        delivery_b = reclaim(delivery_a, "b", t, 2)
        assert claim(b, t, "08:00:59") is None
        assert ack_after_db(b, delivery_b) == 0
        assert token(delivery_a[0], "b", 2, t) == delivery_b
        assert claim(b, t, "08:01:00") == (t, 2)
        attempt_b = (t, 2)
        with a.transaction():
            assert not write_receipt(a, attempt_a, "08:01:01", 99)
        assert guarded_ack(delivery_a) == 0
        assert durable_receipt(panel, t) is None

        class InjectedRollback(Exception):
            pass

        try:
            with b.transaction():
                assert write_receipt(b, attempt_b, "08:01:02", 12)
                assert durable_receipt(panel, t) is None and ack_after_db(panel, delivery_b) == 0
                try:
                    ack_after_db(b, delivery_b)
                except ValueError:
                    pass
                else:
                    raise AssertionError("accepted ACK inside the uncommitted write")
                raise InjectedRollback("before commit")
        except InjectedRollback:
            pass
        assert durable_receipt(panel, t) is None and token(delivery_b[0], "b", 2, t) == delivery_b
        with b.transaction():
            assert write_receipt(b, attempt_b, "08:01:03", 12)
        assert durable_receipt(panel, t) == (2, 12)
        # Model a crash boundary by deliberately omitting the ACK after the real commit.
        assert token(delivery_b[0], "b", 2, t) == delivery_b
        delivery_c = reclaim(delivery_b, "c", t, 3)
        assert claim(c, t, "08:02:03") is None
        assert ack_after_db(c, delivery_b) == 0
        assert ack_after_db(c, delivery_c) == 1
        assert ack_after_db(c, delivery_c) == 0 and pending(delivery_c[0]) == []
        duplicate_event = fresh("c", t)
        assert claim(c, t, "08:02:04") is None
        assert ack_after_db(c, duplicate_event) == 1
        assert panel.execute("SELECT task_id,epoch,units FROM shipment_receipt").fetchall() == [(t, 2, 12)]
        assert panel.execute("SELECT status,epoch FROM job WHERE id='UNRELATED'").fetchone() == ("READY", 0)
        print(f"Redis 7.4.12 and PostgreSQL {version}, psycopg {psycopg.__version__}")
        print("PASS: Redis took over before SQL lease; no write/ACK; exact expiry advanced SQL epoch 1 to 2")
        print("PASS: stale write 0, stale ACK 0; rollback leaves pending; post-COMMIT no-ACK recovered by c")
        print("PASS: duplicate event and ACK cannot duplicate receipt; SHIP-42 receipt (epoch=2, units=12)")


if __name__ == "__main__":
    pg, work, server, cli = (Path(arg).resolve() for arg in sys.argv[1:])
    bootstrap = load_file("local_pg", LABS / "postgres-shipment-check-not-valid/verify.py")
    with redis_lab(server, cli, work) as dispatch:
        bootstrap.verify = lambda port, data, password: exercise(port, data, password, dispatch)
        bootstrap.boot(pg, work)
