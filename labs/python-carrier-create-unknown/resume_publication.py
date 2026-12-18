"""Recover a saved carrier response on a non-reusable physical stream and subject."""
from contextlib import closing
import sqlite3
from typing import NamedTuple

from nats.errors import TimeoutError as PublishTimeout
from nats.js.errors import BadRequestError

from generation import Origin, bind_snapshot, origin, prepare_generation, read_plan


class Result(NamedTuple):
    send: str
    binding: str


def initialize_outbox(db):
    """Empty lab DB only. Multiple tickets may compete for the same unbound slot."""
    prepare_generation(db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TRIGGER frozen_plan BEFORE UPDATE OF
            ref, stream, generation, created, subject, seq, publication, body ON recovery_plan
            BEGIN SELECT RAISE(ABORT, 'immutable publication plan'); END""")
        conn.execute("CREATE UNIQUE INDEX publication_id ON recovery_plan(publication)")
        conn.execute("CREATE UNIQUE INDEX bound_position ON recovery_plan(stream,seq) WHERE bound=1")


async def resume(db, archive, ref):
    """Only the stored plan can supply the payload, destination and publication ID."""
    with closing(sqlite3.connect(db)) as conn:
        plan = read_plan(conn, ref)
    hold = Result("SKIPPED", "HOLD")
    if not plan:
        return hold
    stream, generation, created, subject, seq, publication, raw, bound = plan
    if (not generation or not stream.endswith("_" + generation)
            or not subject.endswith("." + generation) or not publication or seq < 1):
        return hold
    info = await archive.stream_info(stream)
    if origin(info) != Origin(generation, created) or info["config"]["subjects"] != [subject]:
        return hold
    tail = info["state"]["last_seq"]
    if tail < seq - 1:
        return hold

    action = "LOOKUP"
    if not bound and tail == seq - 1:
        # The observed tail is not a reservation. The server must check it again.
        try:
            ack = await archive.js.publish(
                subject, raw, timeout=2, stream=stream,
                headers={"Nats-Expected-Last-Sequence": str(seq - 1),
                         "X-Carrier-Publication": publication})
        except BadRequestError as exc:
            if exc.err_code != 10071:
                raise
            action = "RACED"
        except PublishTimeout:
            action = "UNKNOWN"
        else:
            if (ack.stream, ack.seq) != (stream, seq):
                return Result("UNEXPECTED_ACK", "HOLD")
            action = "SENT"

    # Even an accepted publish needs exact read-back. Never chase a newer slot.
    return Result(action, await bind_snapshot(db, archive, ref, plan))
