"""Qualify a recovering publication by its original, managed stream generation."""
from contextlib import closing
from dataclasses import dataclass
import json
import sqlite3

from nats.js.errors import NotFoundError


EPOCH_KEY = "carrier.archive.generation"


@dataclass(frozen=True)
class Origin:
    generation: str
    created: str


class Archive:
    def __init__(self, nc):
        self.nc = nc
        self.js = nc.jetstream()

    async def stream_info(self, stream):
        # The 2.13.0 StreamInfo wrapper drops "created"; keep the raw server response.
        response = await self.nc.request(f"$JS.API.STREAM.INFO.{stream}", b"{}", timeout=2)
        result = json.loads(response.data)
        error = result.get("error")
        if error and error.get("code") == 404:
            return {}
        if error:
            raise RuntimeError(f"stream info failed: {error.get('err_code')}")
        return result

    async def get_msg(self, stream, *, seq):
        return await self.js.get_msg(stream, seq=seq)


def origin(info):
    metadata = info.get("config", {}).get("metadata") or {}
    generation = metadata.get(EPOCH_KEY)
    created = info.get("created")
    return Origin(generation, created) if generation and created else None


def prepare_generation(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE recovery_plan (
            ref TEXT PRIMARY KEY, stream TEXT NOT NULL, generation TEXT NOT NULL,
            created TEXT NOT NULL, subject TEXT NOT NULL, seq INTEGER NOT NULL,
            publication TEXT NOT NULL, body BLOB NOT NULL, bound INTEGER NOT NULL DEFAULT 0
        ) STRICT""")


async def save_plan(db, js, ref, stream, subject, publication, raw):
    # A publication whose exact original identity is unknown is not recoverable
    # by this method. Provision a new generation value on each new stream.
    info = await js.stream_info(stream)
    identity = origin(info)
    if identity is None:
        raise ValueError("stream generation was not provisioned")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO recovery_plan VALUES(?,?,?,?,?,?,?,?,0)",
                     (ref, stream, identity.generation, identity.created, subject,
                      info["state"]["last_seq"] + 1, publication, raw))


def read_plan(conn, ref):
    return conn.execute("""SELECT stream,generation,created,subject,seq,publication,body,bound
                            FROM recovery_plan WHERE ref=?""", (ref,)).fetchone()


def matches(message, plan):
    _, _, _, subject, seq, publication, raw, _ = plan
    headers = message.headers or {}
    return (message.seq == seq and message.subject == subject and message.data == raw
            and headers.get("X-Carrier-Publication") == publication)


async def recover_generation(db, js, ref):
    with closing(sqlite3.connect(db)) as conn:
        plan = read_plan(conn, ref)
    if not plan:
        return "HOLD"
    return await bind_snapshot(db, js, ref, plan)


async def bind_snapshot(db, js, ref, plan):
    """Prove this exact plan before binding, even when network I/O took a long time."""
    stream, generation, created, _, seq, _, _, _ = plan
    expected = Origin(generation, created)
    try:
        if origin(await js.stream_info(stream)) != expected:
            return "HOLD"
        message = await js.get_msg(stream, seq=seq)
        if not matches(message, plan) or origin(await js.stream_info(stream)) != expected:
            return "HOLD"
    except NotFoundError:
        return "HOLD"

    # Preserve the qualified binding, not a naked stream name and position.
    # Separate consumers must also verify that identity before using the binding.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = read_plan(conn, ref)
        if latest is None or latest[:-1] != plan[:-1]:
            return "HOLD"
        if latest[-1]:
            return "REPLAY"
        conn.execute("UPDATE recovery_plan SET bound=1 WHERE ref=?", (ref,))
        return "BOUND"
