"""Read-only reconciliation of sealed merchandise receipts and their line assignments."""
import csv
from hashlib import sha256
from io import StringIO
from dataclasses import dataclass
from pathlib import Path
import re
from numbers import Integral

import pandas as pd

from discount_audit import LIMIT, audit_discounted
from reconcile import LINE

PAYMENT = ["channel", "merchant", "payment_id"]
CELL = PAYMENT + LINE
ENTRY = ["channel", "merchant", "entry_id"]


@dataclass(frozen=True)
class Seal:
    """Declared distinct counts from the source, before any export retries."""
    batch_id: str
    state: str
    payments: int
    cells: int
    entries: int


def read_receipts(path):
    """Parse a local UTF-8 export without inferring identifier or missing-value types."""
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return _parse_receipts(stream)


def read_parts(batch_id, manifest, deliveries):
    """Trusted independent list of (basename, SHA-256 hex) and local staged paths."""
    if not _identifier(batch_id):
        raise ValueError("invalid receipt batch")
    expected = {}
    for name, digest in manifest:
        if (not _identifier(name) or Path(name).name != name or name in expected
                or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)):
            raise ValueError("invalid receipt manifest")
        expected[name] = digest
    if not expected:
        raise ValueError("empty receipt manifest")

    parts = {}
    for delivery in deliveries:
        path = Path(delivery)
        name = path.name
        if name not in expected:
            raise ValueError("unexpected receipt part")
        payload = path.read_bytes()
        if sha256(payload).hexdigest() != expected[name]:
            raise ValueError("receipt part mismatch")
        if name not in parts:
            frame = _parse_receipts(StringIO(payload.decode("utf-8-sig"), newline=""))
            if not frame.batch_id.eq(batch_id).all():
                raise ValueError("mixed receipt batches")
            parts[name] = frame
    if parts.keys() != expected.keys():
        raise ValueError("missing receipt part")
    return pd.concat([parts[name] for name in expected], ignore_index=True)


def _parse_receipts(stream):
    fields = ["batch_id", "currency", *PAYMENT, "order_id", "status", "received_cents"]
    rows = []
    reader = csv.reader(stream, strict=True)
    try:
        if next(reader, None) != fields:
            raise ValueError("unexpected receipt header")
        for row in reader:
            if len(row) != len(fields) or any(
                not _identifier(v) or any(c in v for c in '\r\n\x00"') for v in row[:-1]
            ):
                raise ValueError("invalid receipt fields")
            cents = row[-1]
            if not re.fullmatch(r"[1-9][0-9]{0,9}", cents) or int(cents) > LIMIT:
                raise ValueError("invalid receipt cents")
            rows.append([*row[:-1], int(cents)])
    except csv.Error as exc:
        raise ValueError("malformed receipt CSV") from exc
    if not rows:
        raise ValueError("empty receipt export")
    # Keep duplicates until the sealed batch and conflicting payloads are checked.
    return pd.DataFrame(rows, columns=fields, dtype=object)


def _identifier(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _evidence(frame, batch, ids, amount, key, count):
    fields = ["batch_id", "currency", *ids, amount]
    if (not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique
            or set(frame.columns) != set(fields)):
        raise ValueError(f"invalid columns for {amount}")
    rows = frame[fields].copy().reset_index(drop=True)
    for name in fields[:-1]:
        if not all(map(_identifier, rows[name])):
            raise ValueError(f"invalid {name}")
        rows[name] = rows[name].astype("string")
    if not rows.batch_id.eq(batch).all() or not rows.currency.eq("CNY").all():
        raise ValueError("wrong batch or currency")
    if not all(isinstance(v, Integral) and not isinstance(v, bool)
               and 0 <= int(v) <= LIMIT for v in rows[amount]):
        raise ValueError(f"invalid {amount}")
    rows[amount] = pd.array(rows[amount], dtype="Int64")
    # Collapse only an exact retransmission. Never drop a conflicting payload.
    rows = rows.drop_duplicates()
    if rows.duplicated(key).any():
        raise ValueError(f"conflicting {amount}")
    if not isinstance(count, Integral) or isinstance(count, bool) or count <= 0 or len(rows) != count:
        raise ValueError(f"incomplete {amount}")
    return rows.drop(columns=["batch_id", "currency"])


def _sum(rows, keys, field):
    def bounded(values):
        total = sum(map(int, values))
        if total > LIMIT:
            raise ValueError("amount exceeds order limit")
        return total

    return rows.groupby(keys, as_index=False, sort=True)[field].agg(bounded)


def _pair(left, right, keys):
    matched = left.merge(right, how="outer", on=keys, validate="one_to_one", indicator=True)
    if not matched["_merge"].eq("both").all():
        raise ValueError("different payment or line sets")
    return matched.drop(columns="_merge")


def audit_payments(orders, prices, reviewed_at, frozen, seal, payments, plan, entries, *,
                   cancellations=None, require_price_book=False, require_all_lines=False,
                   restorations=None):
    """Return line and payment-by-line differences for one closed CNY batch.

    Each payment belongs to one order. Plan rows and observed journal entries
    must independently cover the same cells, including explicit zeroes.
    Set require_all_lines only when each payment must cover every line of its order.
    """
    if not isinstance(require_all_lines, bool):
        raise ValueError("invalid coverage policy")
    if (not isinstance(seal, Seal) or not _identifier(seal.batch_id)
            or not _identifier(seal.state) or seal.state != "SEALED"):
        raise ValueError("unsealed batch")
    settled = _evidence(payments, seal.batch_id, PAYMENT + ["order_id", "status"],
                        "received_cents", PAYMENT, seal.payments)
    if not settled.status.eq("SUCCESS").all() or not settled.received_cents.gt(0).all():
        raise ValueError("positive settled payments required")
    expected = _evidence(plan, seal.batch_id, CELL, "planned_cents", CELL, seal.cells)
    posted = _evidence(entries, seal.batch_id, CELL + ["entry_id"], "entry_cents", ENTRY, seal.entries)
    actual = _sum(posted, CELL, "entry_cents").rename(columns={"entry_cents": "posted_cents"})
    cells = _pair(expected, actual, CELL)

    # Check receipt ownership as well as the amount. A payment cannot span orders.
    for field in ("planned_cents", "posted_cents"):
        totals = _pair(settled, _sum(cells, PAYMENT + ["order_id"], field), PAYMENT + ["order_id"])
        if not totals.received_cents.eq(totals[field]).all():
            raise ValueError(f"receipt differs from {field}")

    lines = audit_discounted(orders, prices, reviewed_at, frozen, _sum(cells, LINE, "posted_cents"),
                             cancellations=cancellations, restorations=restorations,
                             require_price_book=require_price_book)
    lines = _pair(lines, _sum(cells, LINE, "planned_cents"), LINE)
    if not lines.paid.eq(lines.planned_cents).all():
        raise ValueError("plan differs from frozen lines")
    if require_all_lines:
        # Each cell is unique, its order matches its receipt, and every line
        # belongs to the audited sale. Equal counts now prove full coverage
        # without constructing a payments x lines cross join.
        required = lines.groupby("order_id").size()
        covered = cells.groupby(PAYMENT + ["order_id"]).size().reset_index(name="covered")
        if not covered.covered.eq(covered.order_id.map(required)).all():
            raise ValueError("missing payment-line assignment")
    cells["assignment_delta"] = cells.posted_cents - cells.planned_cents
    for report in (lines, cells):
        report.insert(0, "batch_id", seal.batch_id)
    return (lines.sort_values(LINE).reset_index(drop=True),
            cells.sort_values(CELL).reset_index(drop=True))
