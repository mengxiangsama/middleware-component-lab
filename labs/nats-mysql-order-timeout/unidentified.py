"""Store unidentifiable alerts by trusted archive position, optionally scoped to its lifetime."""
import pymysql
from pymysql.constants import SERVER_STATUS

from incident import EventConflict, Unidentified, identity_part, record
from verify_max_deliver import ADVISORY


def save_evidence(db, key, subject, reason, raw, *, lifetime=None):
    if lifetime is None:
        insert = ("INSERT INTO expiry_unidentified "
                  "(source_key,archive_name,archive_seq,advisory_subject,reason,raw_payload) "
                  "VALUES (%s,%s,%s,%s,%s,UNHEX(%s))")
        lookup = ("SELECT advisory_subject,reason,raw_payload FROM expiry_unidentified "
                  "WHERE source_key=%s AND archive_name=%s AND archive_seq=%s FOR SHARE")
    else:
        key = (*key, *lifetime)
        insert = ("INSERT INTO expiry_archive_evidence "
                  "(source_key,archive_name,archive_seq,archive_label,stream_created,"
                  "advisory_subject,reason,raw_payload) VALUES (%s,%s,%s,%s,%s,%s,%s,UNHEX(%s))")
        lookup = ("SELECT advisory_subject,reason,raw_payload FROM expiry_archive_evidence "
                  "WHERE source_key=%s AND archive_name=%s AND archive_seq=%s "
                  "AND archive_label=%s AND stream_created=%s FOR SHARE")
    if db.server_status & SERVER_STATUS.SERVER_STATUS_IN_TRANS:
        raise RuntimeError("evidence requires an idle connection")
    db.begin()
    try:
        with db.cursor() as cur:
            try:
                # Hex parameters preserve arbitrary bytes even with a UTF-8 client charset.
                cur.execute(insert, (*key, subject, reason, raw.hex()))
                outcome = "ISOLATED"
            except pymysql.err.IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                cur.execute(lookup, key)
                if cur.fetchone() != (subject, reason, raw):
                    raise EventConflict("archive evidence mismatch") from error
                outcome = "ISOLATED_REPLAY"
    except BaseException:
        db.rollback()
        raise
    db.commit()
    return outcome


def store(db, source, archive, consumer, msg, *, lifetime=None):
    """Use the delivered archive position. Neither the body nor a delivery attempt is its key."""
    meta = msg.metadata
    seq = meta.sequence.stream
    if (msg.subject != ADVISORY or meta.stream != archive or meta.consumer != consumer
            or type(seq) is not int or not 0 < seq < 2**64):
        raise ValueError("unexpected advisory delivery")
    key = identity_part(source), identity_part(archive), seq
    try:
        # The existing ticket path retains its strict policy on same-ID conflicts.
        return record(db, source, msg.subject, msg.data)
    except Unidentified as invalid:
        return save_evidence(db, key, msg.subject.encode("ascii"), invalid.args[0], msg.data,
                             lifetime=lifetime)


async def handle_delivery(db, source, archive, consumer, msg):
    outcome = store(db, source, archive, consumer, msg)
    await msg.ack_sync(timeout=2)
    return outcome
