"""Validate original fee tokens before MySQL normalizes JSON."""
import json
import re

import pymysql

_AMOUNT = re.compile(r"(-?)(0|[1-9][0-9]{0,9})(?:[.]([0-9]{1,2}))?")
MAX_BYTES = 64 * 1024
MAX_ITEMS = 1000


class NumberToken(str):
    """Distinguish JSON number tokens from strings with the same text."""


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON member: {key}")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("invalid JSON constant")


def normalize(raw):
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise ValueError("fee payload limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                          parse_int=NumberToken, parse_float=NumberToken,
                          parse_constant=reject_constant)
    except RecursionError as exc:
        raise ValueError("fee payload nesting") from exc
    if type(data) is not dict or data.get("currency") != "CNY":
        raise ValueError("expected CNY fee document")
    fees = data.get("fees")
    if type(fees) is not list or len(fees) > MAX_ITEMS:
        raise ValueError("invalid fee array")
    cents = []
    for pos, fee in enumerate(fees, 1):
        token = fee.get("amount") if type(fee) is dict else None
        match = _AMOUNT.fullmatch(token) if type(token) is NumberToken else None
        if match is None:
            raise ValueError(f"fee {pos}: expected plain cent-exact number")
        sign, whole, fraction = match.groups()
        value = 100 * int(whole) + int((fraction or "").ljust(2, "0"))
        cents.append(-value if sign else value)
    return cents


def accept(db, batch_id, raw, *, before_commit=lambda: None):
    """Batch identity has already been scoped by the caller; no in-place correction."""
    cents = normalize(raw)
    db.begin()
    try:
        with db.cursor() as cur:
            try:
                cur.execute("INSERT INTO raw_fee_receipt VALUES (%s,%s,%s,%s)",
                            (batch_id, raw, json.dumps(cents), sum(cents)))
            except pymysql.err.IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                cur.execute("""
                    SELECT original,total_cents FROM raw_fee_receipt WHERE batch_id=%s FOR UPDATE
                """,(batch_id,))
                original, total = cur.fetchone()
                if raw != original:
                    raise ValueError("batch already bound to different bytes")
                result = ("replay", total)
            else:
                before_commit()
                result = ("accepted", sum(cents))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return result
