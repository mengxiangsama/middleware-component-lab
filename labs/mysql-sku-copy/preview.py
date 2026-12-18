"""Server-side previews. Only a matching, still-current batch may be copied."""
import json
import uuid

import pymysql
from pymysql.constants import SERVER_STATUS

from verify import execute as sql, tx
from verify_copy import insert_target, plan

MODE = "reviewed-copy-v1"


def validate(db, tenant, operation):
    if db.server_status & SERVER_STATUS.SERVER_STATUS_IN_TRANS:
        raise RuntimeError("copy requires an idle connection")
    if (type(tenant) is not int or not 0 < tenant < 2**31
            or not isinstance(operation, bytes) or not 0 < len(operation) <= 40):
        raise ValueError("invalid tenant or operation")


def locked_receipt(db, key):
    rows = sql(db, """SELECT state,plan FROM copy_receipt
                      WHERE tenant_id=%s AND operation_id=%s FOR UPDATE""", key)
    if not rows:
        return "MISSING", None
    state, raw = rows[0]
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get("mode") != MODE:
        return "CONFLICT", None
    return state, doc


def current(db, tenant, move):
    # Use the same lock order as a source write followed by its revision trigger.
    rows = sql(db, """SELECT s.spu_id,s.barcode,s.mall_cent,r.revision
                      FROM sku AS s STRAIGHT_JOIN sku_revision AS r
                        ON r.tenant_id=s.tenant_id AND r.sku_id=s.sku_id
                      WHERE s.tenant_id=%s AND s.sku_id=%s FOR UPDATE""",
               (tenant, int(move["from"])))
    if not rows:
        return None
    spu, barcode, price, revision = rows[0]
    return {"from": move["from"], "to": move["to"], "revision": str(revision),
            "spu": None if spu is None else str(spu), "barcode_hex": barcode.hex(),
            "mall_cent": price}


def preview(db, tenant, operation, ids):
    """Persist exactly one immutable plan per tenant and operation. Never refresh in place."""
    validate(db, tenant, operation)
    moves = sorted(plan(ids), key=lambda row: int(row["from"]))
    key = tenant, operation
    with tx(db):
        try:
            sql(db, """INSERT INTO copy_receipt (tenant_id,operation_id,plan,state)
                       VALUES (%s,%s,JSON_OBJECT(),'PENDING')""", key)
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            state, doc = locked_receipt(db, key)
            if doc is None or [{"from": x["from"], "to": x["to"]} for x in doc["items"]] != moves:
                return "CONFLICT", None
            return state, doc

        items = [current(db, tenant, move) for move in moves]
        if None in items:
            raise ValueError("source or revision missing")
        doc = {"mode": MODE, "preview_id": uuid.uuid4().hex, "items": items}
        sql(db, """UPDATE copy_receipt SET plan=%s
                   WHERE tenant_id=%s AND operation_id=%s""", (json.dumps(doc), *key))
        return "PENDING", doc


def confirm(db, tenant, operation, preview_id):
    """The caller supplies authenticated scope and the preview handle, never row values."""
    validate(db, tenant, operation)
    key = tenant, operation
    with tx(db):
        state, doc = locked_receipt(db, key)
        if doc is None:
            return state
        if doc["preview_id"] != preview_id:
            return "CONFLICT"
        # A lost response must not turn a successful copy into a stale preview.
        if state == "COPIED":
            return "REPLAY"
        if state != "PENDING":
            return state

        items = doc["items"]
        if any(current(db, tenant, item) != item for item in items):
            outcome = "STALE"
        else:
            with db.cursor() as cur:
                for item in items:
                    insert_target(cur, tenant, item, bytes.fromhex(item["barcode_hex"]), item["mall_cent"])
            outcome = "COPIED"
        sql(db, """UPDATE copy_receipt SET state=%s
                   WHERE tenant_id=%s AND operation_id=%s""", (outcome, *key))
        return outcome
