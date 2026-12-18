"""One shipment number can repeat across trusted carrier account namespaces."""
from hashlib import sha256
import json

from import_shipments import read_verified_shipments
from verify import execute as sql, tx


class WaybillConflict(ValueError):
    pass


def register(db, supplier, batch, carrier, account, workbook, approved_rows, *, staged=lambda: None):
    """Account and approved_rows come from a trusted server-side plan, not Excel."""
    limits = (48, 48, 32, 48)
    if any(not isinstance(k, bytes) or not 1 <= len(k) <= n
           for k, n in zip((supplier, batch, carrier, account), limits)):
        raise ValueError("invalid import scope")
    rows = read_verified_shipments(workbook, approved_rows)
    if not 1 <= len(rows) <= 1000 or any(len(track.encode()) > 128 for track, _ in rows):
        raise ValueError("small batch scope exceeded")
    body = json.dumps(sorted(rows), ensure_ascii=True, separators=(",", ":")).encode("ascii")
    finger = sha256(body).digest()
    totals = (len(rows), sum(qty for _, qty in rows))
    if totals[1] > 2**63-1:
        raise ValueError("piece count exceeds laboratory limit")
    with tx(db):
        if not sql(db, """SELECT 1 FROM approved_import_account
                       WHERE supplier=%s AND carrier=%s AND carrier_account=%s FOR SHARE""",
                   (supplier, carrier, account)):
            return "UNRECOGNIZED_ACCOUNT", None
        sql(db, """INSERT INTO scoped_import VALUES(%s,%s,%s,%s,%s,%s,%s,FALSE)
                   ON DUPLICATE KEY UPDATE sealed=sealed""",
            (supplier, batch, carrier, account, finger, *totals))
        old, = sql(db, """SELECT carrier,carrier_account,fingerprint,row_count,piece_count,sealed
                         FROM scoped_import WHERE supplier=%s AND batch_id=%s FOR UPDATE""", (supplier, batch))
        if old[:5] != (carrier, account, finger, *totals):
            return "REQUEST_CONFLICT", None
        if old[-1]:
            return "REPLAY", totals
        for track in sorted({t.encode("utf-8") for t, _ in rows}):
            key = (carrier, account, track)
            sql(db, """INSERT INTO waybill_owner VALUES(%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE tracking=tracking""", (*key, supplier, batch))
            if sql(db, """SELECT supplier,batch_id FROM waybill_owner
                         WHERE carrier=%s AND carrier_account=%s AND tracking=%s FOR UPDATE""", key) != ((supplier, batch),):
                raise WaybillConflict("tracking is owned by another batch in this carrier account")
        for i, (track, qty) in enumerate(rows, 1):
            sql(db, "INSERT INTO scoped_import_line VALUES(%s,%s,%s,%s,%s)",
                (supplier, batch, i, track.encode("utf-8"), qty))
        sql(db, "UPDATE scoped_import SET sealed=TRUE WHERE supplier=%s AND batch_id=%s", (supplier, batch))
        staged()
        return "SAVED", totals
