"""Recreate only the private alert archive, including between commit and ACK."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

import nats
from nats.errors import NoRespondersError, TimeoutError as NatsTimeout
from nats.js.api import AckPolicy, ConsumerConfig, StorageType
from nats.js.errors import NotFoundError
import pymysql

from archive_generation import ApprovedArchive, ArchiveChanged, LABEL, describe
from incident import EventConflict
from integration import BASELINE, CLOSED, PAID, epoch_ms, scan_once, seed
from nats_runtime import start_nats
from run_lab import state
from unidentified import store
from verify import interrupt, main
from verify_incident import READER, SOURCE, reader, tickets
from verify_max_deliver import ADVISORY
from verify_quarantine import ARCHIVE, capture, delivery
from verify_unidentified import BROKEN, evidence, row


def records(db):
    with db.cursor() as cur:
        cur.execute("SELECT source_key,archive_name,archive_label,stream_created,archive_seq,"
                    "advisory_subject,reason,raw_payload,status FROM expiry_archive_evidence "
                    "ORDER BY stream_created")
        return list(cur.fetchall())


def expected(plan, status):
    return (SOURCE.encode(), ARCHIVE.encode(), plan.label.encode(), plan.created.encode(),
            2, ADVISORY.encode(), "MALFORMED", BROKEN, status)


def check_tickets(db, wanted):
    assert tickets(db) == wanted
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM expiry_ticket")
        assert cur.fetchone() == (len(wanted),)


@contextmanager
def after_commit(db, effect):
    commit = db.commit

    def inject():
        commit()
        effect()

    db.commit = inject
    try:
        yield
    finally:
        db.commit = commit


async def recreate(url, bodies):
    # Destructive fixture step only. Both generations deliberately copy the same label.
    async with await nats.connect(url, allow_reconnect=False) as admin:
        js = admin.jetstream()
        assert await js.delete_stream(ARCHIVE)
        await js.add_stream(name=ARCHIVE, subjects=[ADVISORY], storage=StorageType.FILE,
                            no_ack=True, max_msgs=100, max_age=3600, metadata={LABEL: "expiry-east"})
        # Simulate an operator recording the identity at provisioning, before intake.
        plan = ApprovedArchive(SOURCE, ARCHIVE, *await describe(admin, ARCHIVE))
        for raw in bodies:
            await admin.publish(ADVISORY, raw)
        await admin.flush(timeout=2)
        async with asyncio.timeout(4):
            while (await js.stream_info(ARCHIVE)).state.messages != len(bodies):
                await asyncio.sleep(.05)
        return plan


async def provision(js, plan):
    await js.add_consumer(ARCHIVE, config=ConsumerConfig(
        durable_name=plan.durable, ack_policy=AckPolicy.EXPLICIT,
        ack_wait=1, max_ack_pending=1, max_deliver=-1))


async def progress(js, plan, floor, waiting, pending):
    info = await js.consumer_info(ARCHIVE, plan.durable)
    assert (info.ack_floor.stream_seq, info.num_pending, info.num_ack_pending) == (
        floor, waiting, pending), info


async def rejected(action, error):
    try:
        await action
    except error:
        return
    raise AssertionError(f"expected {error}")


async def delayed_completion(url, nc):
    # A worker that already passed its final check can finish after the stream changed.
    # Both messages are synthetic. Reusing the durable here is a negative control only.
    js = nc.jetstream()
    for reuse in (True, False):
        plans = []
        messages = []
        for _ in range(2):
            plan = await recreate(url, [BROKEN])
            plans.append(plan)
            if reuse:
                sub = await reader(js)
            else:
                await provision(js, plan)
                sub = await plan.bind(nc)
            messages.append(await delivery(sub, 1, 1, BROKEN))
            await sub.unsubscribe()
        stale, current = messages
        assert plans[0].created != plans[1].created
        assert (stale.metadata.consumer == current.metadata.consumer) == reuse
        info = await js.consumer_info(ARCHIVE, current.metadata.consumer)
        assert (info.ack_floor.stream_seq, info.num_ack_pending) == (0, 1)
        if reuse:
            await stale.ack_sync(timeout=2)
            info = await js.consumer_info(ARCHIVE, READER)
            assert (info.ack_floor.stream_seq, info.num_ack_pending) == (1, 0)
            print("PASS fixed durable: late completion advanced the new floor 0 -> 1, unacked 1 -> 0")
        else:
            await rejected(stale.ack_sync(timeout=.25), (NoRespondersError, NatsTimeout))
            await progress(js, plans[1], 0, 0, 1)
            await current.ack_sync(timeout=2)
            await progress(js, plans[1], 1, 0, 0)
            print("PASS distinct durable: late completion left new floor=0, unacked=1 until current ACK")


async def exercise_alerts(url, cfg, db, observer):
    async with await nats.connect(url, allow_reconnect=False) as nc:
        # Generate two real delivery-limit advisories, then replay those exact bytes
        # into controlled positions around a deliberately malformed message.
        first, second = await capture(nc, db, observer)
        js = nc.jetstream()
        await delayed_completion(url, nc)
        old = await recreate(url, [first, BROKEN])
        await provision(js, old)
        sub = await old.bind(nc)
        assert await old.handle(nc, db, await delivery(sub, 1, 1, first)) == "CREATED"
        with db.cursor() as cur:
            cur.execute("UPDATE expiry_ticket SET status='REVIEWING'")
            assert cur.rowcount == 1
        prior = {first: ("REVIEWING", None)}
        check_tickets(observer, prior)
        stale = await delivery(sub, 2, 1, BROKEN)
        await progress(js, old, 1, 0, 1)

        # Negative control: run only the old storage logic, never its ACK.
        assert store(db, SOURCE, ARCHIVE, old.durable, stale) == "ISOLATED"
        with db.cursor() as cur:
            cur.execute("UPDATE expiry_unidentified SET status='RESOLVED'")
        assert evidence(observer) == [row(ARCHIVE, 2, BROKEN, "RESOLVED")]

        new = None

        def swap():
            nonlocal new
            assert records(observer) == [expected(old, "OPEN")]
            with ThreadPoolExecutor(max_workers=1) as pool:
                new = pool.submit(asyncio.run, recreate(url, [first, BROKEN, second])).result(timeout=10)

        with after_commit(db, swap):
            await rejected(old.handle(nc, db, stale), ArchiveChanged)
        assert not stale.is_acked and old.label == new.label and old.created != new.created
        assert old.durable != new.durable
        await sub.unsubscribe()
        with db.cursor() as cur:
            cur.execute("UPDATE expiry_archive_evidence SET status='REVIEWING'")
            assert cur.rowcount == 1
        previous = [expected(old, "REVIEWING")]
        assert records(observer) == previous
        print("PASS cutover after commit: copied label, different creation time; old evidence retained, no ACK")

        await rejected(old.bind(nc), ArchiveChanged)
        await rejected(replace(new, label="wrong").bind(nc), ArchiveChanged)
        await rejected(new.bind(nc), NotFoundError)
        assert (await js.stream_info(ARCHIVE)).state.consumer_count == 0
        await provision(js, new)
        sub = await new.bind(nc)
        assert await new.handle(nc, db, await delivery(sub, 1, 1, first)) == "REPLAY"
        check_tickets(observer, prior)
        current = await delivery(sub, 2, 1, BROKEN)
        await rejected(old.handle(nc, db, stale), ArchiveChanged)
        await rejected(new.handle(nc, db, stale), ValueError)
        assert not stale.is_acked and not current.is_acked and records(observer) == previous
        await progress(js, new, 1, 1, 1)
        print("PASS bindings: old plan, wrong label, missing durable and stale delivery rejected; new floor=1")

        assert store(db, SOURCE, ARCHIVE, new.durable, current) == "ISOLATED_REPLAY"
        assert evidence(observer) == [row(ARCHIVE, 2, BROKEN, "RESOLVED")]
        print("PASS negative control: same archive, seq=2 and bytes reused one RESOLVED legacy row")

        def stop():
            raise InterruptedError("committed before ACK")

        with after_commit(db, stop):
            await rejected(new.handle(nc, db, current), InterruptedError)
        both = previous + [expected(new, "OPEN")]
        assert records(observer) == both and not current.is_acked
        await progress(js, new, 1, 1, 1)
        print("PASS new commit interrupted: old REVIEWING, new OPEN, one waiting and one unacked")
        await sub.unsubscribe()

    # Reconnect with the original approved tuple. Never infer a new one from a retry.
    async with await nats.connect(url, allow_reconnect=False) as nc:
        sub = await new.bind(nc)
        with closing(pymysql.connect(**cfg)) as recovered:
            retry = await delivery(sub, 2, 2, BROKEN)
            # Only the current row is damaged. Matching bytes in the old row cannot authorize ACK.
            with recovered.cursor() as cur:
                update = ("UPDATE expiry_archive_evidence SET raw_payload=%s "
                          "WHERE stream_created=%s AND archive_seq=2")
                cur.execute(update, (b"wrong", new.created))
                assert cur.rowcount == 1
                await rejected(new.handle(nc, recovered, retry), EventConflict)
                assert not retry.is_acked and records(observer)[0] == previous[0]
                await progress(nc.jetstream(), new, 1, 1, 1)
                cur.execute(update, (BROKEN, new.created))
                assert cur.rowcount == 1
            print("PASS damaged new evidence: matching old bytes did not authorize ACK; floor=1")
            retry = await delivery(sub, 2, 3, BROKEN)
            assert await new.handle(nc, recovered, retry) == "ISOLATED_REPLAY"
            assert records(observer) == both
            assert await new.handle(nc, recovered, await delivery(sub, 3, 1, second)) == "CREATED"
        check_tickets(observer, {**prior, second: ("OPEN", None)})
        await progress(nc.jetstream(), new, 3, 0, 0)
        assert (await nc.jetstream().stream_info(ARCHIVE)).state.consumer_count == 1
        print("PASS redelivery: two evidence rows, one REVIEWING ticket plus one OPEN, floor=3, pending=0")
    assert all(state(observer, oid) == BASELINE for oid in (11, 13))


def exercise(mysql, broker):
    cfg = seed(mysql, epoch_ms() + 180000, "nats_expiry_archive_generation")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        with db.cursor() as cur:
            for name in ("incident.sql", "unidentified.sql", "archive_generation.sql"):
                cur.execute(Path(__file__).with_name(name).read_text(encoding="utf-8"))
        with TemporaryDirectory(prefix="order-generation-") as directory:
            with start_nats(broker, Path(directory), "generation") as url:
                asyncio.run(exercise_alerts(url, cfg, db, observer))
        assert not Path(directory).exists()
        before = (tickets(observer), records(observer))
        assert scan_once(db, epoch_ms(), limit=1) == [11, 13]
        assert scan_once(db, epoch_ms(), limit=1) == []
        assert {oid: state(observer, oid) for oid in range(11, 17)} == {
            11: CLOSED, 12: PAID, 13: CLOSED, 14: BASELINE, 15: BASELINE, 16: BASELINE}
        assert (tickets(observer), records(observer)) == before
        print("PASS broker stopped: scan=[11, 13], each stock 7/11 -> 10/15 once, next=[]")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, broker = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda config, _: exercise(config, broker))
