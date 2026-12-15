"""Store an expiry advisory before ACK. Never infer an order from a stream sequence."""
import hashlib
import json
import re

import pymysql
from pymysql.constants import SERVER_STATUS

from integration import DURABLE, STREAM
from verify_max_deliver import ADVISORY


class EventConflict(ValueError):
    """Same source and event ID but different bytes. Do not ACK or overwrite."""


class Unidentified(ValueError):
    """Only these two failures are eligible for separate archive-based review."""


def unique_fields(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("ambiguous advisory field")
        values[key] = value
    return values


def reject_constant(_):
    raise ValueError("nonstandard JSON constant")


def parse_advisory(raw):
    try:
        event = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                           parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Unidentified("MALFORMED") from error
    if (not isinstance(event, dict)
            or event.get("type") != "io.nats.jetstream.advisory.v1.max_deliver"
            or event.get("stream") != STREAM or event.get("consumer") != DURABLE
            or type(event.get("stream_seq")) is not int or not 0 < event["stream_seq"] < 2**64
            or type(event.get("deliveries")) is not int or event["deliveries"] < 1):
        raise ValueError("unexpected expiry advisory")
    if "id" not in event:
        raise Unidentified("MISSING_ID")
    return event


def identity_part(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", value):
        raise ValueError("invalid source or event ID")
    return value.encode("ascii")


def save_conflict(cur, identity, original, incoming):
    """Caller holds the original ticket's shared lock until commit."""
    key = (*identity, hashlib.sha256(incoming).hexdigest())
    try:
        cur.execute(
            "INSERT INTO expiry_conflict "
            "(source_key,event_id,incoming_sha256,ticket_raw,incoming_raw) "
            "VALUES (%s,%s,UNHEX(%s),%s,%s)", (*key, original, incoming))
        return "QUARANTINED"
    except pymysql.err.IntegrityError as error:
        if error.args[0] != 1062:
            raise
        cur.execute(
            "SELECT ticket_raw,incoming_raw FROM expiry_conflict "
            "WHERE source_key=%s AND event_id=%s AND incoming_sha256=UNHEX(%s) FOR SHARE", key)
        # The digest only locates a candidate. Never acknowledge on a hash match alone.
        if cur.fetchone() != (original, incoming):
            raise EventConflict("quarantine evidence mismatch") from error
        return "QUARANTINE_REPLAY"


def record(db, source, subject, raw, *, quarantine_conflicts=False):
    """Use a dedicated idle connection. The caller supplies the trusted source namespace."""
    if subject != ADVISORY or not isinstance(raw, bytes) or not 0 < len(raw) <= 65535:
        raise ValueError("unexpected subject or payload length")
    event = parse_advisory(raw)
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
                prior = cur.fetchone()
                if prior is None:
                    raise EventConflict("missing ticket after duplicate key") from error
                if prior[0] == raw:
                    outcome = "REPLAY"
                elif quarantine_conflicts is True:
                    outcome = save_conflict(cur, identity, prior[0], raw)
                else:
                    raise EventConflict("advisory payload conflict") from error
    except BaseException:
        db.rollback()
        raise
    # A commit exception is indeterminate. Discard this connection and leave the message unacked.
    db.commit()
    return outcome


async def handle(db, source, msg, *, quarantine_conflicts=False):
    outcome = record(db, source, msg.subject, msg.data,
                     quarantine_conflicts=quarantine_conflicts)
    await msg.ack_sync(timeout=2)
    return outcome
