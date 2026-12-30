"""Reconcile unit quotes and net merchandise postings on different bases."""
from numbers import Integral

import pandas as pd

from reconcile import LINE, reconcile


LIMIT = 1_000_000_000  # Same per-order gross bound as the allocation lab.
ALLOCATION = ["gross", "coupon_part", "promo_part", "paid", "coupon", "promo"]


def _lines(frame, fields):
    if (frame.empty or not frame.columns.is_unique
            or not set(LINE + fields).issubset(frame.columns)):
        raise ValueError("incomplete evidence")
    rows = frame[LINE + fields].copy().reset_index(drop=True)
    for key in LINE:
        if not all(isinstance(v, str) and v.strip() for v in rows[key]):
            raise ValueError(f"invalid {key}")
        rows[key] = rows[key].astype("string")
    if rows.duplicated(LINE).any():
        raise ValueError("duplicate order line")
    for field in fields:
        minimum = 1 if field == "quantity" else 0
        if not all(isinstance(v, Integral) and not isinstance(v, bool)
                   and minimum <= int(v) <= LIMIT for v in rows[field]):
            raise ValueError(f"invalid {field}")
        rows[field] = pd.array(rows[field], dtype="Int64")
    return rows


def _attach(left, right):
    merged = left.merge(right, on=LINE, how="outer", validate="one_to_one", indicator=True)
    if not merged["_merge"].eq("both").all():
        raise ValueError("different line sets")
    return merged.drop(columns="_merge")


def audit_discounted(orders, prices, reviewed_at, frozen, postings, *, cancellations=None,
                     require_price_book=False, restorations=None):
    """Require complete batches of sealed orders, frozen allocations and independently
    posted merchandise amounts. Compare unit snapshots to quotes and line totals
    to obligations. The review cut controls quote visibility, not settlement time.
    """
    sale = _lines(orders, ["quantity", "snapshot_cents"])
    allocation = _lines(frozen, ALLOCATION)
    receipts = _lines(postings, ["posted_cents"])
    # Both factors are bounded by 10**9, so multiplication fits a signed BIGINT.
    sale["extended"] = sale.quantity * sale.snapshot_cents
    checks = _attach(_attach(sale, allocation), receipts)
    if (checks.extended != checks.gross).any():
        raise ValueError("unit times quantity differs from frozen gross")
    if (checks.gross - checks.coupon_part - checks.promo_part != checks.paid).any():
        raise ValueError("frozen net mismatch")
    for _, lines in checks.groupby("order_id", sort=False):
        if sum(map(int, lines.gross)) > LIMIT:
            raise ValueError("order exceeds allocation limit")
        for field in ("coupon", "promo"):
            if (lines[field].nunique() != 1
                    or sum(map(int, lines[field + "_part"])) != lines[field].iloc[0]):
                raise ValueError("allocation differs from header")

    # A missing/withdrawn quote cannot overwrite the independently known net.
    quotes = reconcile(orders, prices, reviewed_at, require_action=True, cancellations=cancellations,
                       require_price_book=require_price_book, restorations=restorations)
    checks["paid_delta"] = checks.posted_cents - checks.paid
    return _attach(quotes, checks.drop(columns=["extended", "snapshot_cents"]))
