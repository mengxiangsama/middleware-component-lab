"""Audit all-units prices from complete, immutable ladders, one order line at a time."""
from numbers import Integral

import pandas as pd

from reconcile import LINE, SCOPE, _compare, _instant, _lookup, _table

BOOK = SCOPE + ["price_book"]
VERSION = BOOK + ["effective_at", "revision"]


def _integer(value, low):
    if (isinstance(value, bool) or not isinstance(value, Integral)
            or not low <= int(value) < 2**63):
        raise ValueError("invalid ladder integer")
    return int(value)


def _ladder(action, count, tiers):
    if not isinstance(tiers, (tuple, list)) or len(tiers) != _integer(count, 0):
        raise ValueError("tier count mismatch")
    if (action == "SET") != bool(tiers):
        raise ValueError("SET needs tiers and WITHDRAW must be empty")
    pairs = []
    for pair in tiers:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("expected [minimum units, unit cents]")
        pairs.append((_integer(pair[0], 1), _integer(pair[1], 0)))
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("duplicate tier threshold")
    # Reordering tiers in the same message does not create another revision.
    return tuple(sorted(pairs))


def _snapshots(prices, cut):
    fields = VERSION + ["received_at", "action", "tier_count", "tiers"]
    if not prices.columns.is_unique or set(prices) != set(fields):
        raise ValueError("expected complete ladder snapshots")
    raw = prices.reset_index(drop=True)
    quotes = _table(raw, BOOK, "effective_at", ["revision"], received_by=cut)
    quotes["tiers"] = [
        _ladder(row.action, row.tier_count, row.tiers)
        for row in raw.loc[quotes.index].itertuples(index=False)
    ]
    quotes = quotes.sort_values("received_at").drop_duplicates(VERSION + ["action", "tiers"])
    if quotes.duplicated(VERSION).any():
        raise ValueError("conflicting ladder revision")
    quotes = quotes.sort_values(["effective_at", "revision"]).reset_index(drop=True)
    quotes["rank"] = quotes.index
    return quotes


def _view(lines, quotes, *, at_order):
    # Pick the whole revision first. A deleted threshold must not survive independently.
    selected = _lookup(lines, quotes, BOOK, at_order=at_order)
    thresholds = {}
    minimums, prices = [], []
    for units, tiers in zip(lines.quantity, selected.tiers, strict=True):
        minimum = cents = pd.NA
        if isinstance(tiers, tuple) and tiers:
            if tiers not in thresholds:
                thresholds[tiers] = pd.Index([k for k, _ in tiers], dtype="int64")
            pos = thresholds[tiers].searchsorted(units, side="right") - 1
            if pos >= 0:
                minimum, cents = tiers[pos]
        minimums.append(minimum)
        prices.append(cents)
    selected["cents"] = pd.array(prices, dtype="Int64")
    result = _compare(lines, selected)
    result["min_units"] = pd.array(minimums, dtype="Int64")
    result.loc[result.cents.isna(), "min_units"] = pd.NA
    gap = result.cents.isna() & ~result.status.isin(["NO_QUOTE", "WITHDRAWN", "STALE"])
    result.loc[gap, "status"] = "NO_TIER"
    return result


def reconcile_tiers(orders, prices, reviewed_at):
    """Compare checkout and audit prices. Quantity is the original line quantity."""
    if not orders.columns.is_unique or set(orders) != set(
            LINE + BOOK + ["ordered_at", "snapshot_cents", "quantity"]):
        raise ValueError("expected original order lines with quantity")
    cut = _instant(reviewed_at)
    lines = _table(orders, LINE + BOOK, "ordered_at", ["snapshot_cents", "quantity"])
    if (lines.quantity <= 0).any():
        raise ValueError("quantity must be positive")
    if lines.duplicated(LINE).any() or (lines.ordered_at > cut).any():
        raise ValueError("duplicate order line or order later than review")
    lines = lines.sort_values(["ordered_at", *LINE]).reset_index(drop=True)
    lines["snapshot_missing"] = lines.snapshot_cents.isna()
    lines["reviewed_at"] = cut
    quotes = _snapshots(prices, cut)
    then = _view(lines, quotes, at_order=True)
    audit = _view(lines, quotes, at_order=False)
    return pd.concat([lines, then.add_prefix("then_"), audit.add_prefix("audit_")], axis=1)
