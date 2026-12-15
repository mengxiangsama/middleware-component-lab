"""Store an expiry advisory before ACK. Never infer an order from a stream sequence."""
import json
import re

import pymysql
from pymysql.constants import SERVER_STATUS

from integration import DURABLE, STREAM
from verify_max_deliver import ADVISORY


class EventConflict(ValueError):
    """Same source and event ID but different bytes. Do not ACK or overwrite."""


def identity_part(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", value):
        raise ValueError("invalid source or event ID")
    return value.encode("ascii")


def record(db, source, subject, raw):
    """Use a dedicated idle connection. The caller supplies the trusted source namespace."""
    if subject != ADVISORY or not isinstance(raw, bytes) or not 0 < len(raw) <= 65535:
        raise ValueError("unexpected subject or payload length")
    event = json.loads(raw)
    if (event["type"] != "io.nats.jetstream.advisory.v1.max_deliver"
            or event["stream"] != STREAM or event["consumer"] != DURABLE
            or type(event["stream_seq"]) is not int or not 0 < event["stream_seq"] < 2**64
            or type(event["deliveries"]) is not int or event["deliveries"] < 1):
        raise ValueError("unexpected expiry advisory")
    identity = (identity_part(source), identity_part(event["id"]))
    if db.server_status & SERVER_STATUS.SERVER_STATUS_IN_TRANS:
        raise RuntimeError("ticket writer requires an idle connection")
    db.begin()
    try:
        with db.cursor() as cur:
            try:
                cur.execute(
                    "INSERT INTO expiry_ticket (source_key,event_id,stream_seq,raw_event) "
                    "VALUES (%s,%s,%s,%s)", (*identity, event["stream_seq"], raw))
                outcome = "CREATED"
            except pymysql.err.IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                cur.execute("SELECT raw_event FROM expiry_ticket "
                            "WHERE source_key=%s AND event_id=%s FOR SHARE", identity)
                if cur.fetchone() != (raw,):
                    raise EventConflict("advisory payload conflict") from error
                outcome = "REPLAY"
    except BaseException:
        db.rollback()
        raise
    # A commit exception is indeterminate. Discard this connection and leave the message unacked.
    db.commit()
    return outcome


async def handle(db, source, msg):
    outcome = record(db, source, msg.subject, msg.data)
    await msg.ack_sync(timeout=2)
    return outcome
