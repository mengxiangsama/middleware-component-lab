"""One serialized publisher. Reread immutable versions or reuse the checked rows."""
from hashlib import sha256
import json
from pathlib import Path

SQL = Path(__file__).with_name("attribution.sql").read_text()
STREAMS = {
    "p": ("paid_boxes", "id,shop_id,box_id,buyer_id,paid_ms,cents", "paid_ms"),
    "v": ("box_views", "shop_id,box_id,buyer_id,view_ms,action,entry", "view_ms"),
}
DAY, HALF_HOUR = 86400000, 1800000
MAX_SLICE_ROWS = 10000


def canonical(rows):
    return json.dumps(rows, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def manifest(rows):
    return len(rows), sha256(canonical(sorted(rows, key=canonical)).encode("ascii")).hexdigest()


def rows(db, sql, params=None):
    return [json.loads(line) for line in db.query(sql, "JSONEachRow", params).splitlines()]


def scopes(start):
    """Report day starts at Beijing midnight; three required input slices."""
    if (start + 8 * 3600000) % DAY:
        raise ValueError("expected Beijing midnight")
    return {"p": (start, start + DAY), "prev": (start - HALF_HOUR, start),
            "v": (start, start + DAY)}


EXTERNAL_STRUCTURE = ("kind String, shop_id UInt64, box_id UInt64, buyer_id UInt64, "
                      "event_ms Int64, id UInt64, cents UInt64, action String, entry String")


def checked_lines(inputs):
    """One JSONEachRow stream for the client's single stdin, with distinct row roles."""
    for key, records in inputs.items():
        for row in records:
            common = {field: row[field] for field in ("shop_id", "box_id", "buyer_id")}
            if key == "p":
                yield canonical(dict(common, kind="p", event_ms=row["paid_ms"],
                                     id=row["id"], cents=row["cents"], action="", entry=""))
            else:
                yield canonical(dict(common, kind="v", event_ms=row["view_ms"],
                                     id=0, cents=0, action=row["action"], entry=row["entry"]))


def checked_result(db, inputs, params):
    # Reuse the attribution rules, but never silently fall back to a live source.
    views = "FROM box_views"
    payments = "FROM paid_boxes AS p"
    if SQL.count(views) != 1 or SQL.count(payments) != 1:
        raise ValueError("expected both attribution sources exactly once")
    query = SQL.replace(views, """FROM (
            SELECT shop_id, box_id, buyer_id, event_ms AS view_ms, action, entry
            FROM checked_input WHERE kind='v'
        )""").replace(payments, """FROM (
            SELECT id, shop_id, box_id, buyer_id, event_ms AS paid_ms, cents
            FROM checked_input WHERE kind='p'
        ) AS p""")
    data = "".join(line + "\n" for line in checked_lines(inputs))
    # A stream cut exactly between records can still parse. Losing just a view
    # can leave every payment amount identical but change the credited entry.
    query = f"""SELECT attributed_rows.*,
                       (SELECT count() FROM checked_input) AS received_rows
                FROM ({query}) AS attributed_rows ORDER BY order_id"""
    text = db.checked_query(query, EXTERNAL_STRUCTURE, data, params)
    result = [json.loads(line) for line in text.splitlines()]
    expected = sum(len(batch) for batch in inputs.values())
    if any(row.pop("received_rows") != expected for row in result):
        return None
    return result


def archive(db, report_id, start, certified, *, checked=False):
    # certified maps scope -> (immutable source version, exact expected count, digest).
    required = scopes(start)
    if set(certified) != set(required):
        return "PENDING_SCOPE", None
    params = {"report_id": report_id, "from_ms": start, "to_ms": start + DAY}
    basis = {"start_ms": start, "certified": certified}
    if checked:
        basis["input_mode"] = "checked-rows-v1"
    claims = canonical(basis)
    old = rows(db, "SELECT claims,result FROM closed_attribution WHERE report_id={report_id:UInt64}", params)
    if old:
        if len(old) != 1 or old[0]["claims"] != claims:
            return "REPORT_CONFLICT", None
        return "REPLAY", json.loads(old[0]["result"])
    inputs = {}
    for key, (lo, hi) in required.items():
        ver, count, digest = certified[key]
        if not 0 <= count <= MAX_SLICE_ROWS:
            return "SLICE_LIMIT", None
        table, columns, field = STREAMS["p" if key == "p" else "v"]
        inputs[key] = rows(db, f"""SELECT {columns} FROM {table}
              WHERE source_version={{version:UInt64}} AND {field}>={{lo:Int64}} AND {field}<{{hi:Int64}} LIMIT {MAX_SLICE_ROWS + 1}""",
                           {"version": ver, "lo": lo, "hi": hi})
        if len(inputs[key]) > MAX_SLICE_ROWS:
            return "SLICE_LIMIT", None
        if manifest(inputs[key]) != (count, digest):
            return "UNRECONCILED:" + key, None
        params[key] = ver
    paid = inputs["p"]
    if len({r["id"] for r in paid}) != len(paid):
        return "DUPLICATE_PAYMENT", None

    if checked:
        result = checked_result(db, inputs, params)
        if result is None:
            return "EXTERNAL_COUNT_MISMATCH", None
    else:
        # These are immutable batches: a late event belongs to a new source version.
        query = SQL.replace("FROM box_views", """FROM box_views
        PREWHERE (view_ms < {from_ms:Int64} AND source_version={prev:UInt64})
              OR (view_ms >= {from_ms:Int64} AND source_version={v:UInt64})""")
        query = query.replace("FROM paid_boxes AS p", """FROM
          (SELECT * FROM paid_boxes WHERE source_version={p:UInt64}) AS p""")
        result = rows(db, query, params)
    if sorted((r["order_id"], r["paid_cents"]) for r in result) != sorted((r["id"], r["cents"]) for r in paid):
        return "PAYMENT_RECONCILIATION_FAILED", None
    # Keep one bounded, self-contained report; store empty results explicitly too.
    db.query("INSERT INTO closed_attribution FORMAT JSONEachRow\n" + canonical({
        "report_id": report_id, "claims": claims, "result": canonical(result)}))
    return "ARCHIVED", result
