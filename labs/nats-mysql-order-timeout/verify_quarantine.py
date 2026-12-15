"""Prove an expiry ticket conflict can be quarantined without losing the next alert."""
import asyncio
from contextlib import closing
import hashlib
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import StorageType
import pymysql

from incident import EventConflict, handle, record
from integration import (
    BASELINE, CLOSED, PAID, epoch_ms, publish_schedule, scan_once, seed, setup,
)
from nats_runtime import start_nats
from run_lab import state
from verify import interrupt, main
from verify_advisory_store import ARCHIVE, wait_for_archive
from verify_incident import READER, SOURCE, reader, tickets
from verify_max_deliver import ADVISORY, exhaust


def conflicts(observer):
    with observer.cursor() as cur:
        cur.execute("SELECT source_key,event_id,incoming_sha256,ticket_raw,incoming_raw,status "
                    "FROM expiry_conflict")
        return cur.fetchall()


async def progress(js, waiting, inflight):
    info = await js.consumer_info(ARCHIVE, READER)
    assert info.config.max_ack_pending == 1 and info.config.max_deliver == -1
    assert (info.num_pending, info.num_ack_pending) == (waiting, inflight), info


async def delivery(sub, position, attempt, raw):
    msg, = await sub.fetch(1, timeout=6)
    assert msg.metadata.stream == ARCHIVE and msg.metadata.sequence.stream == position
    assert msg.metadata.num_delivered == attempt and msg.data == raw
    return msg


async def capture(nc, db, observer):
    js, orders = await setup(nc, ack_wait=1, max_deliver=2)
    await js.add_stream(name=ARCHIVE, subjects=[ADVISORY], storage=StorageType.FILE,
                        no_ack=True, max_msgs=100, max_age=3600)
    due = epoch_ms() + 2500
    with db.cursor() as cur:
        cur.execute("UPDATE shop_order SET expires_at=%s WHERE id IN (11,13)", (due,))
    schedules = {oid: await publish_schedule(js, oid, "tickets", due) for oid in (11, 13)}
    originals = await exhaust(orders, db, observer, due, schedules)
    await wait_for_archive(js)
    pair = [(await js.get_msg(ARCHIVE, seq=i)).data for i in (1, 2)]
    events = [json.loads(raw) for raw in pair]
    assert len({event["id"] for event in events}) == 2
    assert {event["stream_seq"] for event in events} == set(originals.values())
    assert all(event["deliveries"] == 2 for event in events)
    return pair  # Either order may be first. Only the test knows both order IDs.


async def block_and_retry(js, db, observer, first):
    event = json.loads(first)
    # Simulate a pre-existing conflicting ticket. Neither archived message is modified.
    prior = json.dumps(dict(event, stream_seq=event["stream_seq"] + 1000)).encode()
    assert record(db, SOURCE, ADVISORY, prior) == "CREATED"
    with db.cursor() as cur:
        cur.execute("UPDATE expiry_ticket SET status='REVIEWING' WHERE source_key=%s AND event_id=%s",
                    (SOURCE.encode(), event["id"].encode()))
        assert cur.rowcount == 1

    sub = await reader(js)
    msg = await delivery(sub, 1, 1, first)
    try:
        await handle(db, SOURCE, msg)
    except EventConflict:
        pass
    else:
        raise AssertionError("default conflict policy accepted different bytes")
    await progress(js, 1, 1)
    try:
        await sub.fetch(1, timeout=.25)
    except NatsTimeout:
        pass
    else:
        raise AssertionError("unexpected delivery during the first ACK window")
    print("PASS strict policy: first alert unacked, second waiting, pull timed out")

    # Real InnoDB statement failure after insert. No persisted evidence means no ACK.
    with db.cursor() as cur:
        cur.execute("CREATE TRIGGER stop_evidence AFTER INSERT ON expiry_conflict FOR EACH ROW "
                    "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='lab evidence failure'")
    msg = await delivery(sub, 1, 2, first)
    try:
        await handle(db, SOURCE, msg, quarantine_conflicts=True)
    except pymysql.MySQLError as error:
        assert error.args == (1644, "lab evidence failure"), error.args
    else:
        raise AssertionError("evidence insertion should have failed")
    assert not conflicts(observer) and tickets(observer) == {prior: ("REVIEWING", None)}
    await progress(js, 1, 1)
    with db.cursor() as cur:
        cur.execute("DROP TRIGGER stop_evidence")
    print("PASS failed insert: MySQL 1644, 0 conflicts, first still unacked, second waiting")

    # Commit the evidence, deliberately leave the delivery unacknowledged, then disconnect.
    msg = await delivery(sub, 1, 3, first)
    assert record(db, SOURCE, msg.subject, msg.data, quarantine_conflicts=True) == "QUARANTINED"
    evidence = (SOURCE.encode(), event["id"].encode(), hashlib.sha256(first).digest(), prior, first)
    assert conflicts(observer) == ((*evidence, "OPEN"),)
    await progress(js, 1, 1)
    print("PASS committed without ACK: one OPEN conflict with both original byte strings")
    return prior, evidence


async def resume(js, db, observer, pair, prior, evidence):
    first, second = pair
    # Lab-only damaged evidence. The incoming digest and payload still match.
    where = " WHERE source_key=%s AND event_id=%s AND incoming_sha256=%s"
    with db.cursor() as cur:
        cur.execute("UPDATE expiry_conflict SET status='REVIEWING',ticket_raw=%s" + where,
                    (b"lab-damaged", *evidence[:3]))
        assert cur.rowcount == 1
    sub = await reader(js)
    msg = await delivery(sub, 1, 4, first)
    try:
        await handle(db, SOURCE, msg, quarantine_conflicts=True)
    except EventConflict as error:
        assert "evidence mismatch" in str(error)
    else:
        raise AssertionError("a matching digest alone must not permit ACK")
    await progress(js, 1, 1)
    assert conflicts(observer) == ((*evidence[:3], b"lab-damaged", first, "REVIEWING"),)
    print("PASS reconnect: same incoming digest but damaged ticket copy, no ACK")

    # Restore only the injected damage from the test fixture, without resetting status.
    with db.cursor() as cur:
        cur.execute("UPDATE expiry_conflict SET ticket_raw=%s" + where, (prior, *evidence[:3]))
        assert cur.rowcount == 1
    msg = await delivery(sub, 1, 5, first)
    assert await handle(db, SOURCE, msg, quarantine_conflicts=True) == "QUARANTINE_REPLAY"
    await progress(js, 1, 0)
    assert conflicts(observer) == ((*evidence, "REVIEWING"),)
    assert tickets(observer) == {prior: ("REVIEWING", None)}
    print("PASS delivery 5: both payloads verified, REVIEWING preserved, one conflict, ACKed")

    next_msg = await delivery(sub, 2, 1, second)
    assert await handle(db, SOURCE, next_msg, quarantine_conflicts=True) == "CREATED"
    await progress(js, 0, 0)
    assert tickets(observer) == {prior: ("REVIEWING", None), second: ("OPEN", None)}
    assert conflicts(observer) == ((*evidence, "REVIEWING"),)
    print("PASS second alert: first delivery created its own OPEN ticket, 0 pending, 0 unacked")


async def exercise_alerts(url, cfg, observer):
    with closing(pymysql.connect(**cfg)) as db:
        async with await nats.connect(url, allow_reconnect=False) as nc:
            pair = await capture(nc, db, observer)
            prior, evidence = await block_and_retry(nc.jetstream(), db, observer, pair[0])
    with closing(pymysql.connect(**cfg)) as db:
        async with await nats.connect(url, allow_reconnect=False) as nc:
            await resume(nc.jetstream(), db, observer, pair, prior, evidence)
    assert all(state(observer, oid) == BASELINE for oid in (11, 13))


def exercise(mysql, broker):
    cfg = seed(mysql, epoch_ms() + 180000, "nats_expiry_quarantine")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        with db.cursor() as cur:
            for name in ("incident.sql", "quarantine.sql"):
                cur.execute(Path(__file__).with_name(name).read_text(encoding="utf-8"))
        with TemporaryDirectory(prefix="order-quarantine-") as directory:
            with start_nats(broker, Path(directory), "conflicts") as url:
                asyncio.run(exercise_alerts(url, cfg, observer))
        assert not Path(directory).exists()
        before = (tickets(observer), conflicts(observer))
        assert scan_once(db, epoch_ms(), limit=1) == [11, 13]
        assert scan_once(db, epoch_ms(), limit=1) == []
        assert {oid: state(observer, oid) for oid in range(11, 17)} == {
            11: CLOSED, 12: PAID, 13: CLOSED, 14: BASELINE, 15: BASELINE, 16: BASELINE}
        assert (tickets(observer), conflicts(observer)) == before
        print("PASS broker stopped: scan=[11, 13], each stock 7/11 -> 10/15 once, next=[]")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda config, _: exercise(config, broker))
