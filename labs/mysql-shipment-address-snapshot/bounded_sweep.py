"""One page per call. A cursor bounds scheduling, never proves completion."""
from typing import NamedTuple

from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS

from check import prepare
from verify import execute as sql


class Cursor(NamedTuple):
    after: int
    ceiling: int


def sweep_page(db, *, page_size, cursor=None):
    """Use a dedicated autocommit connection and positive shipment IDs.

    Continue with the returned cursor. None means start a fresh pass next time,
    even if the last page had no successful intents. Never ACK from this cursor.
    """
    if type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError("invalid page size")
    if not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("a dedicated idle autocommit connection is required")
    if cursor is None:
        first, ceiling = sql(db, """SELECT MIN(shipment_id),MAX(shipment_id)
                                    FROM shipment WHERE state='QUEUED'""")[0]
        if ceiling is None:
            return [], None
        if first <= 0:
            raise ValueError("nonpositive queued shipment ID")
        cursor = Cursor(0, ceiling)
    if (not isinstance(cursor, Cursor) or any(type(v) is not int for v in cursor)
            or not 0 <= cursor.after < cursor.ceiling < 2**63):
        raise ValueError("invalid sweep cursor")

    # This read is advisory. Recheck the revision under the primary key lock.
    rows = sql(db, """SELECT shipment_id,revision FROM shipment
                      WHERE state='QUEUED' AND shipment_id > %s AND shipment_id <= %s
                      ORDER BY shipment_id LIMIT %s""", (*cursor, page_size))
    outcomes = []
    for shipment, revision in rows:
        operation = f"s:{shipment}:r:{revision}".encode("ascii")
        result = prepare(db, shipment, revision, operation, skip_locked=True)
        outcomes.append((shipment, revision, result))
    if len(rows) < page_size or rows[-1][0] == cursor.ceiling:
        return outcomes, None
    return outcomes, Cursor(rows[-1][0], cursor.ceiling)
