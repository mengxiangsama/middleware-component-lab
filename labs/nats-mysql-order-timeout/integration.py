"""Real JetStream once-schedule + InnoDB, with synthetic independent orders."""
import asyncio
import json
import signal
import socket
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import nats
import pymysql
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import AckPolicy, ConsumerConfig
from run_lab import HERE as MYSQL_LAB, SCAN, attempt_close, attempt_payment, commit_attempt, read, state
from verify import interrupt, main

STREAM = "ORDERS_LAB"
DURABLE = "expiry_worker"
TARGET = "orders.expiry"
SCHEDULE = "orders.schedule"
BASELINE = ("PENDING", ((0, 7), (0, 11)))
PAID = ("PAID", ((0, 7), (0, 11)))
CLOSED = ("CLOSED", ((1, 10), (1, 15)))


def epoch_ms():
    return time.time_ns() // 1_000_000


@contextmanager
def start_nats(binary, root, label):
    root.mkdir(exist_ok=True)
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with (root / f"{label}.log").open("w+") as log:
        proc = subprocess.Popen([str(binary), "-a", "127.0.0.1", "-p", str(port),
                                 "-js", "-sd", str(root / "store")],
                                stdout=log, stderr=log)
        try:
            until = time.monotonic() + 12
            while proc.poll() is None and time.monotonic() < until:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError("local JetStream did not start")
            yield f"nats://127.0.0.1:{port}"
        except BaseException:
            log.seek(0)
            print(log.read()[-3000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)

def seed(config, due, database="nats_timeout_lab"):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute(f"CREATE DATABASE {database}")  # Only fixed lab names call seed.
        db.select_db(database)
        for ddl in (MYSQL_LAB / "schema.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
        for oid in range(11, 17):
            # Keep the early check separate from all normally due orders.
            expires = due + 60000 if oid == 16 else due
            cur.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)", (oid, expires))
            cur.executemany("INSERT INTO sku_stock VALUES (%s,%s)", [(oid*10+1, 7), (oid*10+2, 11)])
            cur.executemany("INSERT INTO reservation(order_id,sku_id,quantity) VALUES (%s,%s,%s)",
                            [(oid, oid*10+1, 3), (oid, oid*10+2, 4)])
        assert commit_attempt(db, attempt_payment, 12, due-1)
    return dict(config, database=database)


def scan_once(db, cutoff, limit=2):
    """Start each cycle at the beginning; the database handles duplicate calls."""
    cursor_at, cursor_id = -1, 0
    closed = []
    while True:
        rows = read(db, SCAN, (cutoff, cursor_at, cursor_at, cursor_id, limit))
        if not rows:
            return closed
        for order, _ in rows:
            if commit_attempt(db, attempt_close, order, cutoff):
                closed.append(order)
        cursor_id, cursor_at = rows[-1]


async def publish_schedule(js, order, suffix, due):
    # Use one stable scheduler subject per business schedule identity in production.
    # This experiment uses two distinct scheduler subjects deliberately for order 11.
    timestamp = datetime.fromtimestamp(due/1000, UTC).isoformat(timespec="milliseconds")
    ack = await js.publish(f"{SCHEDULE}.{order}.{suffix}", str(order).encode(),
                           headers={"Nats-Schedule": f"@at {timestamp}",
                                    "Nats-Schedule-Target": f"{TARGET}.{order}"},
                           timeout=2)
    assert ack.stream == STREAM
    return ack.seq


async def setup(nc):
    version = nc.connected_server_version
    assert (version.major, version.minor, version.patch) == (2, 15, 3), version
    # The raw create call is intentional: the pinned Python SDK doesn't expose
    # the allow_msg_schedules field in its StreamConfig dataclass.
    response = await nc.request(f"$JS.API.STREAM.CREATE.{STREAM}",
                                json.dumps({"name": STREAM, "subjects": [SCHEDULE+".*.*", TARGET+".*"],
                                            "storage": "file", "retention": "limits",
                                            "allow_msg_schedules": True}).encode(), timeout=3)
    body = json.loads(response.data)
    assert not body.get("error") and body["config"]["allow_msg_schedules"], body
    js = nc.jetstream()
    sub = await js.pull_subscribe(TARGET+".*", stream=STREAM, durable=DURABLE,
                                 config=ConsumerConfig(durable_name=DURABLE,
                                                       filter_subject=TARGET+".*",
                                                       ack_policy=AckPolicy.EXPLICIT, ack_wait=1.5))
    return js, sub


async def prove(url, mysql):
    nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
    try:
        js, sub = await setup(nc)
        due = ((epoch_ms()+6500)//1000)*1000
        config = seed(mysql,due)
        with closing(pymysql.connect(**config)) as db, closing(pymysql.connect(**config)) as observer:
            early = await js.publish(f"{TARGET}.16", b"16", timeout=2)
            msg, = await sub.fetch(1, timeout=2)
            assert msg.metadata.sequence.stream == early.seq
            assert not commit_attempt(db, attempt_close, 16, epoch_ms())
            await msg.ack_sync(timeout=2)
            assert state(observer,16) == BASELINE
            installed = set()
            for oid, suffix in [(11,"one"),(11,"two"),(12,"one"),(14,"one"),(15,"one")]:
                installed.add(await publish_schedule(js, oid, suffix, due))
            assert len(installed)==5 and due-epoch_ms() > 1200
            try:
                await sub.fetch(1, timeout=0.45)
            except NatsTimeout:
                pass
            else:
                raise AssertionError("delivered before scheduled time")
            assert epoch_ms() < due and state(observer,11) == BASELINE

            observations = {11: [], 12: [], 14: [], 15: []}
            done = 0
            while done < 7:
                msg, = await sub.fetch(1, timeout=12)
                oid = int(msg.data)
                delivered = msg.metadata.num_delivered
                now = epoch_ms()
                assert msg.subject == f"{TARGET}.{oid}" and now >= due
                assert msg.metadata.sequence.stream not in installed
                if oid == 15 and delivered == 1:
                    try:
                        commit_attempt(db,lambda *a: attempt_close(*a,fail_after_first=True),oid,now)
                    except RuntimeError as error:
                        assert str(error) == "injected failure after first SKU"
                    else:
                        raise AssertionError("expected business rollback")
                    assert state(observer,oid) == BASELINE
                    observations[oid].append((delivered,"rollback"))
                    await msg.nak(delay=.18)
                else:
                    closed = commit_attempt(db,attempt_close,oid,now)
                    observations[oid].append((delivered,closed))
                    if not (oid==14 and delivered==1):
                        await msg.ack_sync(timeout=2)
                    else:
                        assert state(observer,oid) == CLOSED
                        # No ACK: prove real redelivery after a committed transaction.
                done += 1
            assert observations[11] == [(1,True),(1,False)], observations
            assert observations[12] == [(1,False)], observations
            assert observations[14] == [(1,True),(2,False)], observations
            assert observations[15] == [(1,"rollback"),(2,True)], observations
            assert state(observer,13) == BASELINE # deliberately never published
            # Two normal timer ticks after the message path. The second sweep is a no-op.
            async def scan_cycles():
                results = []
                for _ in range(2):
                    await asyncio.sleep(.08)
                    results.append(scan_once(db,epoch_ms()))
                return results
            assert await scan_cycles() == [[13],[]]
            assert {oid:state(observer,oid) for oid in range(11,17)} == {
                11:CLOSED,12:PAID,13:CLOSED,14:CLOSED,15:CLOSED,16:BASELINE}
            assert (await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0
            print("PASS: JetStream 2.15.3 @at -> MySQL 8.0.46; no premature close")
            print("published schedules", len(installed), "actual deliveries", observations)
            print("scanner: missing=13 repaired once, next scan empty; every closed SKU pair 10/15")
    finally:
        await nc.close()


async def prove_restart(binary, mysql, root):
    # Keep the same file store across a deliberate, graceful Broker stoppage.
    with start_nats(binary, root, "before-stop") as url:
        nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
        try:
            js, _ = await setup(nc)
            due = ((epoch_ms() + 6500)//1000)*1000
            config = seed(mysql, due, "nats_timeout_restart")
            seq = await publish_schedule(js, 11, "outage", due)
            assert seq > 0 and due-epoch_ms() > 1500
        finally:
            await nc.close()
    assert epoch_ms() < due
    await asyncio.sleep((due-epoch_ms()+350)/1000)
    with closing(pymysql.connect(**config)) as db:
        assert state(db,11) == BASELINE
        caught = scan_once(db,epoch_ms())
        assert caught == [11,13,14,15] and state(db,11) == CLOSED
        with start_nats(binary, root, "after-restart") as url:
            nc = await nats.connect(url, connect_timeout=2, allow_reconnect=False)
            try:
                js = nc.jetstream()
                sub = await js.pull_subscribe(TARGET+".*", stream=STREAM, durable=DURABLE)
                msg, = await sub.fetch(1, timeout=10)
                assert msg.data == b"11" and msg.metadata.sequence.stream > seq
                assert not commit_attempt(db,attempt_close,11,epoch_ms())
                await msg.ack_sync(timeout=2)
                assert state(db,11) == CLOSED
                assert (await js.consumer_info(STREAM,DURABLE)).num_ack_pending == 0
            finally:
                await nc.close()
    print("restart: broker stopped before due; scanner closed 11 during downtime;"
          " same-store restart delivered old wake, no second release")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])

    def exercise(config, _data):
        with TemporaryDirectory(prefix="order-timeout-jetstream-") as directory:
            root = Path(directory)
            with start_nats(broker, root/"initial", "normal") as url:
                asyncio.run(prove(url, config))
            asyncio.run(prove_restart(broker, config, root/"restart"))
        assert not root.exists()
        print("temporary JetStream stores removed")

    main(server, base, lib, exercise=exercise)
