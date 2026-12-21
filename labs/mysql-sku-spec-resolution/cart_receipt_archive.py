"""Move one historical receipt within the same InnoDB transaction."""
import json
import re
from contextlib import suppress

from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS


def archive(db, tenant, buyer, request_id, *, before_delete=lambda: None):
    if not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("expected an idle autocommit connection")
    if (any(type(v) is not int or not 0 < v < 2**64 for v in (tenant, buyer))
            or not isinstance(request_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id)):
        raise ValueError("invalid receipt scope")
    scope = (tenant, buyer, request_id.encode("ascii"))
    db.begin()
    try:
        with db.cursor() as cur:
            result = move(cur, scope, before_delete)
        db.commit()
        return result
    except BaseException:
        with suppress(Exception):
            db.rollback()
        raise


def move(cur, scope, before_delete):
    cur.execute("SELECT generation FROM cart_owner WHERE tenant=%s AND buyer=%s FOR UPDATE", scope[:2])
    active = cur.fetchone()
    if active is None:
        return "no_cart"
    cur.execute("""SELECT 0 source,payload FROM cart_add_receipt
                   WHERE tenant=%s AND buyer=%s AND request_id=%s
                   UNION ALL
                   SELECT 1 source,payload FROM cart_add_receipt_archive
                   WHERE tenant=%s AND buyer=%s AND request_id=%s""", (*scope, *scope))
    rows = cur.fetchall()
    if not rows:
        return "missing"
    if len(rows) > 1:
        return "receipt_conflict"
    origin, payload = rows[0]
    fields = json.loads(payload)
    if (not isinstance(fields, list) or len(fields) != 6
            or type(fields[0]) is not int or not 0 < fields[0] <= active[0]):
        return "unknown_generation"
    if fields[0] == active[0]:
        return "active_generation"
    if origin:
        return "already_archived"
    cur.execute("""INSERT INTO cart_add_receipt_archive
                   SELECT * FROM cart_add_receipt WHERE tenant=%s AND buyer=%s AND request_id=%s""", scope)
    if cur.rowcount != 1:
        raise RuntimeError("expected one receipt insert")
    before_delete()
    cur.execute("""DELETE FROM cart_add_receipt WHERE tenant=%s AND buyer=%s AND request_id=%s""", scope)
    if cur.rowcount != 1:
        raise RuntimeError("expected one receipt delete")
    return "archived"
