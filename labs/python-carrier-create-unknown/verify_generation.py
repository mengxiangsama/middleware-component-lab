#!/usr/bin/env python3
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import nats
from nats.js.api import StorageType, StreamConfig

from generation import (Archive, EPOCH_KEY, matches, origin, prepare_generation, read_plan,
                        recover_generation, save_plan)
from verify_delivery import broker


STREAM = "CARRIER_RECHECK_ARCHIVE"
SUBJECT = "carrier.recheck.sample"
BODY = b'{"ref":"A","tracking":"synthetic-42"}'


async def run(url, folder):
    nc = await nats.connect(url, allow_reconnect=False)
    js = nc.jetstream()
    archive = Archive(nc)
    try:
        async def create(generation=None):
            return await js.add_stream(config=StreamConfig(
                name=STREAM, subjects=[SUBJECT], storage=StorageType.FILE,
                metadata={EPOCH_KEY: generation} if generation else None))

        def probe(ref):
            with closing(sqlite3.connect(db)) as conn:
                return read_plan(conn, ref)

        for mode in ("healthy", "recreated", "recreated-during-read", "copied-generation", "missing-generation"):
            db = folder / f"{mode}.db"
            prepare_generation(db)
            pub = uuid4().hex
            gen = uuid4().hex
            await create(gen if mode != "missing-generation" else None)
            if mode == "missing-generation":
                try:
                    await save_plan(db, archive, "A", STREAM, SUBJECT, pub, BODY)
                except ValueError as exc:
                    assert str(exc) == "stream generation was not provisioned"
                else:
                    raise AssertionError("saved a plan without stream identity")
                assert await recover_generation(db, archive, "A") == "HOLD"
                await js.delete_stream(STREAM)
                print(mode, "plan refused without a provisioned generation")
                continue
            original = origin(await archive.stream_info(STREAM))
            await save_plan(db, archive, "A", STREAM, SUBJECT, pub, BODY)
            plan = probe("A")
            assert plan[1:3] == (original.generation, original.created)
            headers = {"X-Carrier-Publication": pub, "Nats-Expected-Stream": STREAM,
                       "Nats-Expected-Last-Sequence": "0"}
            # Broker receives the original message; deliberately leave the PubAck unread.
            await nc.publish(SUBJECT, BODY, reply=nc.new_inbox(), headers=headers)
            await nc.flush()
            assert matches(await js.get_msg(STREAM, seq=1), plan)

            async def replace():
                assert await js.delete_stream(STREAM)
                await create(gen if mode == "copied-generation" else uuid4().hex)
                replacement = origin(await archive.stream_info(STREAM))
                assert replacement.created != original.created
                assert (replacement.generation == original.generation) == (mode == "copied-generation")
                assert (await js.publish(SUBJECT, BODY, headers=headers)).seq == 1
                current = await js.get_msg(STREAM, seq=1)
                # The legacy position + subject + bytes + publication check sees a match.
                assert matches(current, plan)
                assert all((current.headers or {}).get(k) == v for k, v in headers.items())

            if mode == "healthy":
                assert await recover_generation(db, archive, "A") == "BOUND"
                assert await recover_generation(db, archive, "A") == "REPLAY"
                assert (probe("A"))[-1] == 1
            elif mode in ("recreated", "copied-generation"):
                await replace()
                assert await recover_generation(db, archive, "A") == "HOLD"
                assert probe("A") == plan
            else:
                class ReplaceBetweenReads:
                    async def stream_info(self, name):
                        return await archive.stream_info(name)

                    async def get_msg(self, name, *, seq):
                        await replace()
                        return await js.get_msg(name, seq=seq)

                assert await recover_generation(db, ReplaceBetweenReads(), "A") == "HOLD"
                assert probe("A") == plan
            await js.delete_stream(STREAM)
            print(mode, "matched original and replayed" if mode == "healthy" else "held without binding")
    finally:
        await nc.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit("run without -O and supply nats-server")
    with TemporaryDirectory(prefix="carrier-generation-") as directory:
        root = Path(directory)
        with broker(sys.argv[1], root) as endpoint:
            asyncio.run(run(endpoint, root))
    print("PASS live JetStream generations; temporary broker and SQLite removed")
