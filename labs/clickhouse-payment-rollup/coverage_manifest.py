"""Check a trusted ledger's daily close records before replacing a small payment report."""
from datetime import date, timedelta
from hashlib import sha256
import json
import re


class Rejected(Exception):
    """Keep the current report. Investigate the frozen input or staged data."""


def window_id(window):
    if window is None:
        return "-"  # original lab, caller guarantees complete history
    start, stop = window
    if type(start) is not date or type(stop) is not date or start >= stop:
        raise ValueError("expected a nonempty, half-open calendar interval")
    return f"{start}/{stop}"


def expected_days(window):
    start, stop = map(date.fromisoformat, window.split("/"))
    return [(start + timedelta(days=i)).isoformat() for i in range((stop - start).days)]


def manifest_id(batch, window, manifest):
    """The calendar comes from the job, never from the received dates."""
    if window == "-":
        if manifest is not None:
            raise Rejected("calendar not configured")
        return "-"
    if not isinstance(manifest, dict) or set(manifest) != {"batch", "days"}:
        raise Rejected("missing or malformed manifest")
    if type(manifest["batch"]) is not int or manifest["batch"] != batch:
        raise Rejected("wrong manifest batch")
    days = manifest["days"]
    if not isinstance(days, list):
        raise Rejected("invalid close records")
    for row in days:
        if (not isinstance(row, dict) or set(row) != {"day", "closed", "rows", "sha256"}
                or row["closed"] is not True or type(row["rows"]) is not int or row["rows"] < 0
                or not isinstance(row["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", row["sha256"])):
            raise Rejected("invalid close records")
    if [row["day"] for row in days] != expected_days(window):
        raise Rejected("calendar differs")
    data = json.dumps([window, manifest], sort_keys=True, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def check_input(db, name, batch, window, manifest, *, pinned=None):
    token = manifest_id(batch, window, manifest)
    if pinned is not None and token != pinned:
        raise Rejected("manifest changed")
    if token == "-":
        return token
    # Hash distinct revisions, not just the winner. Encoding matches the producer in
    # verify_coverage.py. Hex escapes even a channel containing colons or newlines.
    sql = f"""
        SELECT toDate(paid_at, 'Asia/Shanghai') AS d, count(),
               lower(hex(SHA256(arrayStringConcat(arraySort(groupArray(payload)), char(10)))))
        FROM (
            SELECT DISTINCT paid_at,
                concat(toString(merchant_id), ':', toString(payment_id), ':', toString(revision), ':',
                       toString(toUnixTimestamp(paid_at)), ':', hex(channel), ':',
                       toString(buyer_id), ':', toString(amount_cents), ':', toString(included)) AS payload
            FROM pay.{name}
        ) GROUP BY d ORDER BY d
    """
    actual = {}
    for line in str(db.query(sql, "TSV")).splitlines():
        day, rows, digest = line.split("\t")
        actual[day] = (int(rows), digest)
    empty = (0, sha256(b"").hexdigest())
    for record in manifest["days"]:
        day = record["day"]
        if actual.pop(day, empty) != (record["rows"], record["sha256"]):
            raise Rejected(f"history differs on {day}")
    if actual:
        raise Rejected("history outside calendar")
    return token
