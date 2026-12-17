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
live = load_file("local_clock", LABS / "postgres-shipment-lease-claim/lock_wait.py")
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


# Target only the task in the stream entry. Use an idle autocommit connection for claims.
def claim_current(conn, task, seconds=60):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("claim must be committed before dispatch")
    if seconds <= 0:
        raise ValueError("positive lease required")
    return conn.execute("""
        WITH candidate AS (
            SELECT id FROM job
            WHERE id=%s AND (status='READY' OR
                (status='RUNNING' AND lease_until <= statement_timestamp()))
            FOR UPDATE SKIP LOCKED
        )
        UPDATE job j SET status='RUNNING', epoch=j.epoch+1,
                         lease_until=clock_timestamp() + make_interval(secs => %s)
        FROM candidate WHERE j.id=candidate.id
        RETURNING j.id,j.epoch
    """, (task, seconds)).fetchone()


def write_current(conn, ticket, units):
    """Run inside one transaction. Never acknowledge based on this return value."""
    if live.finish_in_transaction(conn, ticket) is None:
        return False
    conn.execute("INSERT INTO shipment_receipt VALUES (%s,%s,%s)", (*ticket, units))
    return True


class Stream:
    """Private loopback Redis connection settings can be passed to a spawned worker."""

    def __init__(self, cli_bin, port):
        self.cli_bin = cli_bin
        self.port = port

    def invoke(self, mode, *args):
        return subprocess.check_output([str(self.cli_bin), mode, "-h", "127.0.0.1",
                                        "-p", str(self.port), *args], text=True, timeout=4)

    def __call__(self, *args):
        return json.loads(self.invoke("--json", *args))

    def pending(self, event):
        return self("XPENDING", STREAM, GROUP, event, event, "1")

    def token(self, event, owner, count, task):
        row, = self.pending(event)
        assert (row[0], row[1], row[3]) == (event, owner, count), row
        return event, owner, str(count), task

    def guarded_ack(self, delivery):
        event, owner, count, _task = delivery
        return self("EVAL", ACK_SCRIPT, "1", STREAM, GROUP, event, owner, count)

    def read(self, worker):
        payload = self("XREADGROUP", "GROUP", GROUP, worker, "COUNT", "1", "STREAMS", STREAM, ">")
        entries = payload[STREAM] if isinstance(payload, dict) else dict(payload)[STREAM]
        (event, (field, task)), = entries
        assert field == "job"
        return self.token(event, worker, 1, task)

    def fresh(self, worker, task):
        event = self("XADD", STREAM, "*", "job", task)
        delivery = self.read(worker)
        assert (delivery[0], delivery[3]) == (event, task)
        return delivery

    def reclaim(self, old, worker, task, count):
        # The fixture isolates one pending event. Zero idle time forces the desired interleaving.
        event = old[0]
        batches = self("XAUTOCLAIM", STREAM, GROUP, worker, "0", "0-0", "COUNT", "1")[1]
        assert batches == [[event, ["job", task]]], batches
        return self.token(event, worker, count, task)

    def ack_after_db(self, conn, delivery):
        if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
            raise ValueError("ACK requires a separate autocommit read outside any transaction")
        if durable_receipt(conn, delivery[3]) is None:
            return 0
        return self.guarded_ack(delivery)


def durable_receipt(conn, task):
    return conn.execute("""SELECT r.epoch,r.units FROM job j JOIN shipment_receipt r
        ON r.task_id=j.id AND r.epoch=j.epoch WHERE j.id=%s AND j.status='DONE'""", (task,)).fetchone()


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

            redis = Stream(cli_bin, port)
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
                identity = redis.invoke("--raw", "INFO", "server").splitlines()
                assert "redis_version:7.4.12" in identity and f"process_id:{proc.pid}" in identity
                assert redis("PING") == "PONG"
                print(f"owned Redis pid={proc.pid} port={port}")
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


def exercise(port, data, password, redis, worker_exit=False, link=None):
    opts = dict(host="127.0.0.1", port=port, user="lab", password=password, dbname="postgres",
                connect_timeout=3, options="-c statement_timeout=3000")
    with ExitStack() as stack:
        panel, a, b, c = [stack.enter_context(psycopg.connect(**opts, autocommit=True))
                           for _ in range(4)]
        assert Path(panel.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = panel.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        pid = int((data / "postmaster.pid").read_text().splitlines()[0])
        print(f"owned PostgreSQL pid={pid} port={port}")
        panel.execute(lease.SCHEMA)
        panel.execute("""CREATE TABLE shipment_receipt (
                         task_id text PRIMARY KEY REFERENCES job(id),
                         epoch bigint NOT NULL, units integer NOT NULL CHECK (units>0))""")
        panel.execute("INSERT INTO job(id,priority) VALUES ('SHIP-42',5),('UNRELATED',99)")
        assert redis("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"

        pending, token, guarded_ack = redis.pending, redis.token, redis.guarded_ack
        fresh, reclaim, ack_after_db = redis.fresh, redis.reclaim, redis.ack_after_db

        def claim(conn, task, now):
            return conn.execute(CLAIM_ONE, {"task": task, "now": lease.at(now)}).fetchone()

        def write_receipt(conn, job, now, units):
            # Caller supplies a PostgreSQL transaction; job transition and receipt are atomic.
            moved = conn.execute(lease.COMPLETE, (*job, lease.at(now))).fetchone()
            if moved is None:
                return False
            conn.execute("INSERT INTO shipment_receipt VALUES (%s,%s,%s)", (*job, units))
            return True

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

        # Live database clock: the PEL changes hands before the business lease expires.
        task = "SHIP-43"
        panel.execute("INSERT INTO job(id,priority) VALUES (%s,5)", (task,))
        blocker = stack.enter_context(psycopg.connect(**opts, autocommit=False))
        assert panel.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        delivery_a = fresh("a", task)
        first = claim_current(a, delivery_a[3], seconds=1.5)
        assert first == (task, 1)
        delivery_b = reclaim(delivery_a, "b", task, 2)
        assert claim_current(b, delivery_b[3]) is None

        def still_pending(epoch):
            row = panel.execute("""SELECT j.status,j.epoch,r.task_id
                FROM job j LEFT JOIN shipment_receipt r ON r.task_id=j.id
                WHERE j.id=%s""", (task,)).fetchone()
            assert row == ("RUNNING", epoch, None)
            assert ack_after_db(panel, delivery_b) == 0
            assert token(delivery_b[0], "b", 2, task) == delivery_b

        def delayed_write():
            with a.transaction():
                return write_current(a, first, 99)

        accepted = live.wait_across_expiry(panel, blocker, a, first, delayed_write)
        assert not accepted
        still_pending(1)
        print("PASS expiry while blocked: RUNNING/1, receipts=0, pending=b/2, ACK=0")

        # A busy target must not divert this delivery to a higher priority unrelated job.
        with blocker.transaction():
            held = blocker.execute("SELECT epoch FROM job WHERE id=%s FOR UPDATE", (task,))
            assert held.fetchone() == (1,)
            assert claim_current(b, delivery_b[3]) is None
            still_pending(1)
        assert panel.execute("SELECT status,epoch FROM job WHERE id='UNRELATED'").fetchone() == ("READY", 0)
        print("PASS locked target skipped: pending=b/2, unrelated job untouched")

        second = claim_current(b, delivery_b[3])
        assert second == (task, 2)
        with a.transaction():
            assert not write_current(a, first, 99)
        try:
            write_current(b, second, 12)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted a receipt outside a transaction")

        # A blocked current owner must roll back before retrying the original ticket.
        with blocker.transaction():
            locked = blocker.execute("SELECT epoch FROM job WHERE id=%s FOR UPDATE", (task,))
            assert locked.fetchone() == (2,)
            try:
                with b.transaction():
                    b.execute("SET LOCAL lock_timeout = '150ms'")
                    write_current(b, second, 12)
            except psycopg.errors.LockNotAvailable as exc:
                assert exc.sqlstate == "55P03"
            else:
                raise AssertionError("expected a real row-lock timeout")
            assert b.info.transaction_status == TransactionStatus.IDLE
            still_pending(2)
        print("PASS 55P03: rollback to IDLE, RUNNING/2, receipts=0, pending=b/2, ACK=0")

        # The transition to DONE must roll back if the receipt INSERT fails.
        try:
            with b.transaction():
                write_current(b, second, 0)
        except psycopg.errors.CheckViolation as exc:
            assert exc.sqlstate == "23514"
        else:
            raise AssertionError("zero units should fail the receipt constraint")
        still_pending(2)
        print("PASS 23514: DONE rolled back with receipt, pending=b/2, ACK=0")

        with b.transaction():
            assert write_current(b, second, 12)
            assert durable_receipt(b, task) == (2, 12)
            still_pending(2)  # The independent reader cannot see this uncommitted write.
        assert durable_receipt(panel, task) == (2, 12)
        # Omit B's ACK after commit. C must recover by checking the receipt first.
        delivery_c = reclaim(delivery_b, "c", task, 3)
        assert claim_current(c, delivery_c[3]) is None
        assert ack_after_db(panel, delivery_b) == 0
        assert token(delivery_c[0], "c", 3, task) == delivery_c
        assert ack_after_db(panel, delivery_c) == 1
        assert ack_after_db(panel, delivery_c) == 0 and not pending(delivery_c[0])
        final = panel.execute("""SELECT j.status,j.epoch,j.lease_until,r.epoch,r.units
            FROM job j JOIN shipment_receipt r ON j.id=r.task_id WHERE j.id=%s""", (task,))
        assert final.fetchall() == [("DONE", 2, None, 2, 12)]
        assert panel.execute("SELECT status,epoch FROM job WHERE id='UNRELATED'").fetchone() == ("READY", 0)
        print("PASS SHIP-43 retry: DONE/2, one receipt of 12 units, ACK b=0 c=1 replay=0, pending=0")
        if worker_exit:
            from worker_exit import verify_kills
            verify_kills(opts, panel, redis)
        if link:
            from commit_link import verify_link
            verify_link(opts, panel, redis, *link)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep the assertions enabled")
    extra = sys.argv[5:]
    if extra not in ([], ["--worker-exit"]) and not (len(extra) == 2 and extra[0] == "--commit-link"):
        raise SystemExit("unknown option")
    pg, work, server, cli = (Path(arg).resolve() for arg in sys.argv[1:5])
    bootstrap = load_file("local_pg", LABS / "postgres-shipment-check-not-valid/verify.py")
    with redis_lab(server, cli, work) as dispatch:
        link = (Path(extra[1]).resolve(), work) if len(extra) == 2 else None
        bootstrap.verify = lambda port, data, password: exercise(
            port, data, password, dispatch, extra == ["--worker-exit"], link)
        bootstrap.boot(pg, work)
