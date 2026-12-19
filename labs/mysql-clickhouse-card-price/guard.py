"""Small, frozen MySQL snapshots only. One private MergeTree per attempt."""
from decimal import Context, Decimal, Inexact, InvalidOperation
import re
from uuid import uuid4


class Rejected(ValueError):
    """The candidate must not be used by a report."""


def event_id(value):
    if type(value) is not int or not 1 <= value <= 4294967295:
        raise Rejected("invalid event ID")
    return value


def fixed(value, *, change=False):
    # Require the driver's original Decimal. Converting a float or a
    # previously rounded string cannot recover the producer's precision.
    if not isinstance(value, Decimal) or not value.is_finite():
        raise Rejected("expected finite Decimal")
    if not change and value < 0:
        raise Rejected("negative endpoint")
    limit = Decimal("999999.9999" if change else "99999999.9999")
    if value.copy_abs() > limit:
        raise Rejected("change range" if change else "endpoint range")
    # Ignore Rounded (trailing zeros), trap Inexact (nonzero digits lost).
    # Do not inherit a caller's low precision or rounding traps.
    ctx = Context(prec=12, traps=[Inexact, InvalidOperation])
    try:
        return value.quantize(Decimal("0.0001"), context=ctx)
    except (Inexact, InvalidOperation) as exc:
        raise Rejected("loss of scale") from exc


def prepare(rows, expected_ids):
    """Reconcile an independently frozen ID list before the first INSERT."""
    ids = [event_id(key) for key in expected_ids]
    if not ids or len(set(ids)) != len(ids):
        raise Rejected("invalid manifest")
    expected = {}
    for key, old, new, change in rows:
        key = event_id(key)
        if key in expected:
            raise Rejected("duplicate source ID")
        expected[key] = (fixed(old), fixed(new), fixed(change, change=True))
    if set(expected) != set(ids):
        raise Rejected("source IDs differ")
    return expected


def new_stage(db):
    # No IF NOT EXISTS. Never attach to another attempt's table.
    table = "card_stage_" + uuid4().hex
    db.query(f"""CREATE TABLE {table} (
        event_id UInt32, old_price Decimal(12,4), new_price Decimal(12,4),
        price_change Decimal(10,4)) ENGINE=MergeTree ORDER BY event_id""")
    return table


def check_schema(db, table):
    if not re.fullmatch(r"card_stage_[a-f0-9]{32}", table):
        raise Rejected("not a stage")
    actual = db.query("""SELECT name, type FROM system.columns
        WHERE database=currentDatabase() AND table={stage:String}
        ORDER BY position""", "TSVRaw", {"stage": table}).splitlines()
    if actual != ["event_id\tUInt32", "old_price\tDecimal(12, 4)",
                  "new_price\tDecimal(12, 4)", "price_change\tDecimal(10, 4)"]:
        raise Rejected("wrong columns")


def check_stage(db, table, expected):
    check_schema(db, table)
    seen = set()
    result = db.query(f"""SELECT event_id, old_price, new_price, price_change
        FROM {table} ORDER BY event_id""", "TSVRaw")
    for row in result.splitlines():
        key, *amounts = row.split("\t")
        key = int(key)
        if key in seen:
            raise Rejected("duplicate target ID")
        seen.add(key)
        if expected.get(key) != tuple(map(Decimal, amounts)):
            raise Rejected("target value mismatch")
    if not expected or seen != set(expected):
        raise Rejected("target IDs differ")


def load_once(db, table, rows, expected_ids):
    """Only a successful return identifies a checked candidate. No live switch."""
    expected = prepare(rows, expected_ids)
    check_schema(db, table)
    if db.query(f"SELECT count() FROM {table}", "TSVRaw").strip() != "0":
        raise Rejected("stage not empty")
    for key, (old, new, change) in expected.items():
        db.query(f"""INSERT INTO {table} (event_id,old_price,new_price,price_change)
            SELECT {{id:UInt32}}, toDecimal64({{old:String}},4),
                toDecimal64({{new:String}},4), toDecimal64({{delta:String}},4)""",
                 params={"id": key, "old": format(old, "f"), "new": format(new, "f"),
                         "delta": format(change, "f")})
    check_stage(db, table, expected)
    return table
