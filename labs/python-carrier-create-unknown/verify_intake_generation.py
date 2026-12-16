#!/usr/bin/env python3
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType, StreamConfig

from generation import Archive, EPOCH_KEY, prepare_generation, recover_generation, save_plan
from intake_generation import initialize_inbox, receive
from verify_delivery import broker, reply


class InterruptedIntake(Exception):
    pass


def interrupt():
    raise InterruptedIntake()


def inbox(db):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute("SELECT ref,stream,generation,seq,body FROM qualified_inbox").fetchall()


async def run(endpoint, db):
    prepare_generation(db)
    initialize_inbox(db)
    nc = await nats.connect(endpoint, allow_reconnect=False)
    js = nc.jetstream()
    archive = Archive(nc)
    ref = "parcel-a"
    raw = json.dumps(reply(ref, "SYNTHETIC-42")).encode()
    pub = uuid4().hex
    try:
        async def provision():
            generation = uuid4().hex
            name, subject = f"RECEIPTS_{generation}", f"carrier.recheck.{generation}"
            await js.add_stream(config=StreamConfig(
                name=name, subjects=[subject], storage=StorageType.FILE,
                metadata={EPOCH_KEY: generation}))
            await js.add_consumer(name, config=ConsumerConfig(
                durable_name="intake", ack_policy=AckPolicy.EXPLICIT,
                ack_wait=0.35, max_ack_pending=1))
            return generation, name, subject

        async def fetch(name):
            sub = await js.pull_subscribe_bind(consumer="intake", stream=name)
            try:
                msg, = await sub.fetch(1, timeout=5)
                return msg
            finally:
                await sub.unsubscribe()

        gen, original, old_subject = await provision()
        await save_plan(db, archive, ref, original, old_subject, pub, raw)
        # No PubAck received; recovery qualifies the archived original before intake.
        headers = {"X-Carrier-Publication": pub}
        await nc.publish(old_subject, raw, headers=headers, reply=nc.new_inbox())
        await nc.flush()
        assert await recover_generation(db, archive, ref) == "BOUND"

        _, replacement, replacement_subject = await provision()
        assert (await js.publish(replacement_subject, raw, headers=headers)).seq == 1
        replacement_msg = await fetch(replacement)
        assert replacement_msg.metadata.sequence.stream == 1
        assert replacement_msg.data == raw and replacement_msg.headers["X-Carrier-Publication"] == pub
        assert await receive(db, ref, replacement_msg) == "HOLD_ORIGIN"
        assert inbox(db) == []
        state = await js.consumer_info(replacement, "intake")
        assert state.ack_floor.stream_seq == 0 and state.num_ack_pending == 1

        original_msg = await fetch(original)
        assert original_msg.metadata.sequence.stream == 1
        try:
            await receive(db, ref, original_msg, before_commit=interrupt)
        except InterruptedIntake:
            pass
        else:
            raise AssertionError("commit interruption not simulated")
        assert inbox(db) == []
        retry = await fetch(original)
        assert retry.metadata.num_delivered > original_msg.metadata.num_delivered
        try:
            await receive(db, ref, retry, after_commit=interrupt)
        except InterruptedIntake:
            pass
        else:
            raise AssertionError("ACK interruption not simulated")
        assert inbox(db) == [(ref, original, gen, 1, raw)]
        assert (await js.consumer_info(original, "intake")).ack_floor.stream_seq == 0
        again = await fetch(original)
        assert again.metadata.num_delivered > retry.metadata.num_delivered
        assert await receive(db, ref, again) == "REPLAY"
        assert inbox(db) == [(ref, original, gen, 1, raw)]
        assert (await js.consumer_info(original, "intake")).ack_floor.stream_seq == 1
        assert (await js.consumer_info(replacement, "intake")).ack_floor.stream_seq == 0
        print("replacement seq 1 held, ACK floor 0; original rollback left 0 receipts; "
              "commit-before-ACK redelivery kept 1 qualified receipt, original ACK floor 1")
    finally:
        await nc.close()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("run without -O and supply nats-server")
    with TemporaryDirectory(prefix="carrier-intake-gen-") as directory:
        root = Path(directory)
        with broker(sys.argv[1], root) as url:
            asyncio.run(run(url, root / "receipts.db"))
    print("PASS temporary file streams and SQLite removed")
