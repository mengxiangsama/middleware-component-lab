"""Shared catalog predicates. Lock checks require a fresh transaction."""
import json
from pathlib import Path
import re

QUERY = Path(__file__).with_name("resolve.sql").read_text()


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch("[1-9][0-9]{0,19}", value)) and int(value) < 2**64


def validate(values):
    if values is None:
        raise ValueError("selection was omitted")
    if not isinstance(values, list) or any(
        not isinstance(pair, list) or len(pair) != 2 or not all(map(valid_id, pair))
        for pair in values
    ):
        raise ValueError("selection must be explicit decimal-string axis/value pairs")


def find(cur, tenant, product, values, *, exact):
    validate(values)
    cur.execute(QUERY, dict(tenant=tenant, product=product, selection=json.dumps(values), exact=int(exact)))
    return cur.fetchall()


def check_for_add(cur, tenant, product, seen_revision, values, chosen=None):
    # Publishers must lock this parent and bump its revision on every mapping change.
    cur.execute("SELECT revision FROM product WHERE tenant=%s AND product_id=%s FOR UPDATE", (tenant, product))
    if cur.fetchone() != (seen_revision,):
        return "refresh"
    matches = find(cur, tenant, product, values, exact=True)
    if chosen is not None:
        matches = tuple(row for row in matches if row[0] == chosen)
    if not matches:
        return "no_exact_match"
    if len(matches) != 1:
        return "offer_required"
    sku = matches[0][0]
    cur.execute("""SELECT stock, listed FROM sku
                   WHERE tenant=%s AND product_id=%s AND sku_id=%s FOR UPDATE""", (tenant, product, sku))
    state = cur.fetchone()
    return ("eligible", sku, state[0]) if state and state[1] == 1 and state[0] > 0 else "not_sellable"
