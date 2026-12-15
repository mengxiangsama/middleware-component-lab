"""Isolate synthetic damaged alerts ahead of a real delivery-limit advisory."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import StorageType
import pymysql

from incident import EventConflict, Unidentified, handle, record
from integration import BASELINE, CLOSED, PAID, STREAM, DURABLE, epoch_ms, publish_schedule, scan_once, seed, setup
from nats_runtime import start_nats
from run_lab import state
from unidentified import handle_delivery, store
from verify import interrupt, main
from verify_incident import READER, SOURCE, reader, tickets
from verify_max_deliver import ADVISORY, exhaust
from verify_quarantine import ARCHIVE, delivery, progress

NEXT = ARCHIVE + "_G2"
BROKEN = b'{"type":'
BINARY = b"\xff\x00\x80bad"
SHAPE = dict(type="io.nats.jetstream.advisory.v1.max_deliver", stream=STREAM,
             consumer=DURABLE, stream_seq=857, deliveries=2)
NO_ID = json.dumps(SHAPE).encode()
INJECTED = [BROKEN, NO_ID, BROKEN, BINARY]


def evidence(db):
    with db.cursor() as cur:
        cur.execute("SELECT source_key,archive_name,archive_seq,advisory_subject,reason,"
                    "raw_payload,status FROM expiry_unidentified ORDER BY archive_name,archive_seq")
        return list(cur.fetchall())


def row(archive, seq, raw, status="OPEN"):
    return (SOURCE.encode(), archive.encode(), seq, ADVISORY.encode(),
            "MISSING_ID" if raw == NO_ID else "MALFORMED", raw, status)


async def archive_inputs(nc, name, bodies):
    js = nc.jetstream()
    await js.add_stream(name=name, subjects=[ADVISORY], storage=StorageType.FILE,
                        no_ack=True, max_msgs=100, max_age=3600)
    # Test fixtures only, published inside this private lab. They are NOT server-generated.
    for raw in bodies:
        await nc.publish(ADVISORY, raw)
    await nc.flush(timeout=2)
    async with asyncio.timeout(4):
        while (await js.stream_info(name)).state.messages < len(bodies):
            await asyncio.sleep(.05)
    for seq, raw in enumerate(bodies, 1):
        assert (await js.get_msg(name, seq=seq)).data == raw


async def create_batch(nc, db, observer):
    js, orders = await setup(nc, ack_wait=1, max_deliver=2)
    await archive_inputs(nc, ARCHIVE, INJECTED)
    # The next alert is emitted by JetStream after two actual failed close transactions.
    due = epoch_ms() + 2200
    with db.cursor() as cur:
        cur.execute("UPDATE shop_order SET expires_at=%s WHERE id=11", (due,))
    schedule = await publish_schedule(js, 11, "invalid", due)
    exhausted = await exhaust(orders, db, observer, due, {11: schedule})
    async with asyncio.timeout(5):
        while (await js.stream_info(ARCHIVE)).state.messages < 5:
            await asyncio.sleep(.05)
    raw = (await js.get_msg(ARCHIVE, seq=5)).data
    event = json.loads(raw)
    assert event["stream_seq"] == exhausted[11] and event["deliveries"] == 2
    assert event["id"] and state(observer, 11) == BASELINE
    return raw


def boundaries(db, observer):
    duplicate = NO_ID[:-1] + b',"id":"first","id":"second"}'
    for raw in (b"", b"x" * 65536, duplicate, b"[]", b"{}", b'{"id":NaN}',
                json.dumps(dict(SHAPE, stream="other")).encode(),
                json.dumps(dict(SHAPE, id="")).encode()):
        try:
            record(db, SOURCE, ADVISORY, raw)
        except Unidentified as error:
            raise AssertionError("unexpected fallback") from error
        except ValueError:
            pass
        else:
            raise AssertionError("invalid ticket accepted")
    assert not evidence(observer) and not tickets(observer)
    print("PASS boundaries: empty/oversize, duplicate fields, invalid scope or shape stay outside isolation")


async def blocked(js, db, observer):
    sub = await reader(js)
    msg = await delivery(sub, 1, 1, BROKEN)
    try:
        await handle(db, SOURCE, msg, quarantine_conflicts=True)
    except Unidentified as error:
        assert error.args == ("MALFORMED",)
    else:
        raise AssertionError("same-ID option skipped an unidentified delivery")
    for name, who in ((NEXT, READER), (ARCHIVE, "wrong")):
        try:
            await handle_delivery(db, SOURCE, name, who, msg)
        except ValueError as error:
            assert str(error) == "unexpected advisory delivery"
        else:
            raise AssertionError("wrong archive or consumer accepted")
    await progress(js, 4, 1)
    try:
        await sub.fetch(1, timeout=.2)
    except NatsTimeout:
        pass
    else:
        raise AssertionError("later delivery bypassed the first")
    print("PASS strict: invalid JSON, wrong stream/consumer rejected; 4 waiting, 1 unacked")

    with db.cursor() as cur:
        cur.execute("CREATE TRIGGER reject_bad AFTER INSERT ON expiry_unidentified FOR EACH ROW "
                    "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='lab rollback'")
    msg = await delivery(sub, 1, 2, BROKEN)
    try:
        await handle_delivery(db, SOURCE, ARCHIVE, READER, msg)
    except pymysql.MySQLError as error:
        assert error.args == (1644, "lab rollback")
    else:
        raise AssertionError("failed INSERT acknowledged")
    assert not evidence(observer) and not tickets(observer)
    await progress(js, 4, 1)
    with db.cursor() as cur:
        cur.execute("DROP TRIGGER reject_bad")
    print("PASS storage failure: 1644, zero evidence, no ACK, next deliveries blocked")

    msg = await delivery(sub, 1, 3, BROKEN)
    db.begin()
    try:
        store(db, SOURCE, ARCHIVE, READER, msg)
    except RuntimeError as error:
        assert "idle connection" in str(error)
    else:
        raise AssertionError("borrowed a caller transaction")
    finally:
        db.rollback()
    assert store(db, SOURCE, ARCHIVE, READER, msg) == "ISOLATED"
    assert evidence(observer) == [row(ARCHIVE, 1, BROKEN)]
    await progress(js, 4, 1)
    print("PASS commit before disconnect: one OPEN entry by archive position, no ACK")


async def resume(js, db, observer, real):
    sub = await reader(js)
    msg = await delivery(sub, 1, 4, BROKEN)
    # Deliberately damage one field at a time and restore only from the known fixture.
    for subject, reason, body in [(b"other", "MALFORMED", BROKEN),
                                  (ADVISORY.encode(), "MISSING_ID", BROKEN),
                                  (ADVISORY.encode(), "MALFORMED", b"other")]:
        with db.cursor() as cur:
            cur.execute("UPDATE expiry_unidentified SET status='REVIEWING',advisory_subject=%s,"
                        "reason=%s,raw_payload=%s WHERE archive_seq=1", (subject, reason, body))
            assert cur.rowcount == 1
        try:
            await handle_delivery(db, SOURCE, ARCHIVE, READER, msg)
        except EventConflict as error:
            assert "archive evidence mismatch" in str(error)
        else:
            raise AssertionError("mismatched evidence accepted")
        await progress(js, 4, 1)
    with db.cursor() as cur:
        cur.execute("UPDATE expiry_unidentified SET raw_payload=%s WHERE archive_seq=1", (BROKEN,))
        assert cur.rowcount == 1
    msg = await delivery(sub, 1, 5, BROKEN)
    assert await handle_delivery(db, SOURCE, ARCHIVE, READER, msg) == "ISOLATED_REPLAY"
    expected = [row(ARCHIVE, 1, BROKEN, "REVIEWING")]
    assert evidence(observer) == expected
    await progress(js, 4, 0)
    print("PASS delivery 5: subject, reason and bytes verified; REVIEWING retained, one entry")

    for seq, raw in enumerate(INJECTED[1:], 2):
        msg = await delivery(sub, seq, 1, raw)
        assert await handle_delivery(db, SOURCE, ARCHIVE, READER, msg) == "ISOLATED"
        expected.append(row(ARCHIVE, seq, raw))
    assert evidence(observer) == expected and not tickets(observer)
    await progress(js, 1, 0)
    print("PASS evidence: missing ID, equal bytes at distinct positions, non-UTF8 with NUL; four rows")

    msg = await delivery(sub, 5, 1, real)
    assert await handle_delivery(db, SOURCE, ARCHIVE, READER, msg) == "CREATED"
    await progress(js, 0, 0)
    assert tickets(observer) == {real: ("OPEN", None)}
    assert evidence(observer) == expected
    print("PASS genuine alert: first delivery, one OPEN ticket with no order binding, 0 pending, 0 unacked")
    await sub.unsubscribe()
    return expected


async def exercise_alerts(url, cfg, observer):
    with closing(pymysql.connect(**cfg)) as db:
        boundaries(db, observer)
        async with await nats.connect(url, allow_reconnect=False) as nc:
            real = await create_batch(nc, db, observer)
            await blocked(nc.jetstream(), db, observer)
    with closing(pymysql.connect(**cfg)) as db:
        async with await nats.connect(url, allow_reconnect=False) as nc:
            js = nc.jetstream()
            expected = await resume(js, db, observer, real)
            # Retire the drained test archive. Never reuse its name.
            assert await js.delete_stream(ARCHIVE)
            await archive_inputs(nc, NEXT, [BROKEN])
            sub = await reader(js, archive=NEXT)
            msg, = await sub.fetch(1, timeout=4)
            assert msg.metadata.sequence.stream == 1 and msg.data == BROKEN
            assert await handle_delivery(db, SOURCE, NEXT, READER, msg) == "ISOLATED"
            assert evidence(observer) == expected + [row(NEXT, 1, BROKEN)]
            assert tickets(observer) == {real: ("OPEN", None)}
            info = await js.consumer_info(NEXT, READER)
            assert info.num_pending == info.num_ack_pending == 0
            print("PASS new archive: same bytes at sequence 1, separate fifth row; original review unchanged")
    assert state(observer, 11) == BASELINE and state(observer, 12) == PAID


def exercise(mysql, broker):
    cfg = seed(mysql, epoch_ms() + 180000, "nats_expiry_unidentified")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        with db.cursor() as cur:
            for name in ("incident.sql", "unidentified.sql"):
                cur.execute(Path(__file__).with_name(name).read_text(encoding="utf-8"))
        with TemporaryDirectory(prefix="order-bad-alert-") as directory:
            with start_nats(broker, Path(directory), "bad-alert") as url:
                asyncio.run(exercise_alerts(url, cfg, observer))
        assert not Path(directory).exists()
        before = (tickets(observer), evidence(observer))
        assert scan_once(db, epoch_ms(), limit=1) == [11]
        assert scan_once(db, epoch_ms(), limit=1) == []
        assert {oid: state(observer, oid) for oid in range(11, 17)} == {
            11: CLOSED, 12: PAID, 13: BASELINE, 14: BASELINE, 15: BASELINE, 16: BASELINE}
        assert (tickets(observer), evidence(observer)) == before
        print("PASS broker stopped: scan=[11], stock 7/11 -> 10/15 once, next=[], paid and future untouched")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda config, _: exercise(config, broker))
