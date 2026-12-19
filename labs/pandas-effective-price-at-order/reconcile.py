"""Compare an order line with what was known then and with a later, fixed audit cut."""
from numbers import Integral

import pandas as pd

SCOPE = ["warehouse", "sku"]
LINE = ["order_id", "line_id"]
VERSION = SCOPE + ["effective_at", "revision"]
MAX_AGE = pd.Timedelta(seconds=30)


def _instant(value):
    ts = pd.Timestamp(value)
    if pd.isna(ts) or ts.tzinfo is None:
        raise ValueError("timestamp with explicit offset required")
    return ts.tz_convert("UTC").as_unit("ns")


def _timestamps(column):
    return pd.array([_instant(v) for v in column], dtype="datetime64[ns, UTC]")


def _table(frame, ids, clock, amounts, *, received_by=None):
    if not frame.columns.is_unique:
        raise ValueError("duplicate column")
    fields = ids + [clock] + amounts
    if received_by is not None:
        fields.append("received_at")
        if "action" in frame:
            fields.append("action")
    result = frame[fields].copy().reset_index(drop=True)
    if received_by is not None:
        # A missing receipt cannot be assigned to either side of the cut. Reject it.
        result["received_at"] = _timestamps(result["received_at"])
        result = result.loc[result.received_at <= received_by].copy()
        # Only the legacy, entirely action-less feed implies SET. A missing
        # operation on an individual row must never make an old price usable.
        if "action" not in result:
            result["action"] = "SET"
        if not all(isinstance(v, str) and v in ("SET", "WITHDRAW") for v in result.action):
            raise ValueError("invalid price action")
    result[clock] = _timestamps(result[clock])
    for key in ids:
        if not all(isinstance(v, str) and v.strip() for v in result[key]):
            raise ValueError(f"invalid {key}")
        result[key] = result[key].astype("string")
    for key in amounts:
        minimum = 1 if key == "revision" else 0
        values = result[key]
        if key == "cents":
            withdrawn = result.action == "WITHDRAW"
            if any(v is not None and v is not pd.NA for v in values[withdrawn]):
                raise ValueError("WITHDRAW must not carry cents")
            values = values[~withdrawn]
        for value in values:
            if key == "snapshot_cents" and pd.isna(value):
                continue
            if (not isinstance(value, Integral) or isinstance(value, bool)
                    or not minimum <= int(value) < 2**63):
                raise ValueError(f"invalid {key}")
        result[key] = pd.array(result[key], dtype="Int64")
    return result


def _lookup(lines, quotes, *, at_order):
    # Rank already orders (effective_at, revision). Visibility can arrive out of order.
    events = quotes.copy()
    events["visible_at"] = events["effective_at"]
    if at_order:
        later = events.received_at > events.effective_at
        events.loc[later, "visible_at"] = events.loc[later, "received_at"]
    events = events.sort_values(["visible_at", "rank"])
    best = events.groupby(SCOPE)["rank"].cummax()
    # An older event received late must not displace a newer effective quote.
    timeline = events.loc[events["rank"] == best].drop_duplicates(SCOPE + ["visible_at"], keep="last")
    joined = pd.merge_asof(lines, timeline, left_on="ordered_at", right_on="visible_at",
                           by=SCOPE, direction="backward")
    # The age of the price starts at effectiveness, not receipt or correction.
    stale = joined.ordered_at - joined.effective_at > MAX_AGE
    result = joined[["effective_at", "received_at", "revision", "cents"]].copy()
    result["cents"] = result.cents.mask(stale)
    result["delta"] = joined.snapshot_cents - result.cents
    result["status"] = "DIFFERENT"
    result.loc[result.delta == 0, "status"] = "MATCH"
    result.loc[joined.snapshot_cents.isna(), "status"] = "NO_SNAPSHOT"
    result.loc[stale, "status"] = "STALE"
    # A withdrawal competes in both timelines. Its null price is intentional.
    # No old quote can reappear when the 30s price lifetime elapses.
    result.loc[joined.action == "WITHDRAW", "status"] = "WITHDRAWN"
    result.loc[joined.effective_at.isna(), "status"] = "NO_QUOTE"
    return result


def reconcile(orders, prices, reviewed_at, *, require_action=False):
    """Compare at order and review. SET publishes cents, WITHDRAW suspends
    pricing for this warehouse/SKU until a higher-priority SET is visible.
    Use require_action=True for withdrawal-aware feeds to reject a missing
    column mapping. Only legacy SET-only feeds should omit the action column.
    """
    if require_action and "action" not in prices.columns:
        raise ValueError("missing action column")
    cut = _instant(reviewed_at)
    lines = _table(orders, LINE + SCOPE, "ordered_at", ["snapshot_cents"])
    quotes = _table(prices, SCOPE, "effective_at", ["revision", "cents"], received_by=cut)
    if lines.duplicated(LINE).any() or (lines.ordered_at > cut).any():
        raise ValueError("duplicate order line or order later than review")
    # Collapse identical re-deliveries to their first receipt *inside* this audit cut.
    quotes = quotes.sort_values("received_at")
    quotes = quotes.drop_duplicates(VERSION + ["action", "cents"], keep="first")
    if quotes.duplicated(VERSION).any():
        raise ValueError("conflicting amounts or actions for one price revision")
    quotes = quotes.sort_values(["effective_at", "revision"]).reset_index(drop=True)
    quotes["rank"] = quotes.index
    lines = lines.sort_values(["ordered_at", *LINE]).reset_index(drop=True)
    then = _lookup(lines, quotes, at_order=True)
    audit = _lookup(lines, quotes, at_order=False)
    lines["snapshot_missing"] = lines.snapshot_cents.isna()
    lines["reviewed_at"] = cut
    return pd.concat([lines, then.add_prefix("then_"), audit.add_prefix("audit_")], axis=1)
