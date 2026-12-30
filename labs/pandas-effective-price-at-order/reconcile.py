"""Compare an order line with what was known then and with a later, fixed audit cut."""
import re
from collections import defaultdict
from heapq import heappop, heappush
from numbers import Integral
from operator import attrgetter

import pandas as pd

SCOPE = ["warehouse", "sku"]
LINE = ["order_id", "line_id"]
VERSION = SCOPE + ["effective_at", "revision"]
MAX_AGE = pd.Timedelta(seconds=30)


# Validate raw feed text before Timestamp can truncate fractional seconds.
_WIRE_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])"
)


def _instant(value):
    if isinstance(value, str) and not _WIRE_TIME.fullmatch(value):
        raise ValueError("full timestamp with explicit offset and at most 9 fractional digits required")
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


def _cancellation_times(log, quotes, cut, scope, version, *, reversible=False):
    # Each cancellation targets an exact version. An unknown target
    # cannot safely be interpreted as a suspension or a request to drop a SKU.
    if not log.columns.is_unique or set(log.columns) != set(version + ["cancelled_at"]):
        raise ValueError("expected a version key and cancelled_at")
    voids = log.copy().reset_index(drop=True)
    voids["cancelled_at"] = _timestamps(voids["cancelled_at"])
    voids = voids.loc[voids.cancelled_at <= cut].reset_index(drop=True)
    keys = _table(voids, scope, "effective_at", ["revision"])
    keys["cancelled_at"] = voids.cancelled_at
    if reversible and keys.drop_duplicates().duplicated(version).any():
        raise ValueError("ambiguous repeated cancellation")
    first = keys.sort_values("cancelled_at").drop_duplicates(version)
    matched = first.merge(quotes[version + ["received_at", "rank"]], on=version,
                          how="left", validate="one_to_one", indicator=True)
    if not (matched["_merge"] == "both").all():
        raise ValueError("unknown cancellation target")
    if (matched.cancelled_at < matched.received_at).any():
        raise ValueError("cancellation before first receipt")
    return dict(zip(matched["rank"], matched.cancelled_at))


def _restoration_times(log, quotes, cut, scope, version, cancelled):
    fields = version + ["cancelled_at", "restored_at"]
    if not log.columns.is_unique or set(log.columns) != set(fields):
        raise ValueError("expected exact cancellation and restoration timestamps")
    rows = log.copy().reset_index(drop=True)
    rows["restored_at"] = _timestamps(rows.restored_at)
    rows = rows.loc[rows.restored_at <= cut].reset_index(drop=True)
    keys = _table(rows, scope, "effective_at", ["revision"])
    keys["cancelled_at"] = _timestamps(rows.cancelled_at)
    keys["restored_at"] = rows.restored_at
    matched = keys.drop_duplicates().merge(quotes[version + ["rank"]], on=version,
                                           how="left", validate="many_to_one")
    restored = {}
    for row in matched.itertuples(index=False):
        if cancelled.get(row.rank) != row.cancelled_at or row.restored_at <= row.cancelled_at:
            raise ValueError("unknown or unordered cancellation reversal")
        if row.rank in restored:
            raise ValueError("multiple restorations of one version")
        restored[row.rank] = row.restored_at
    return restored


def _at_order_after_cancellations(lines, quotes, cancelled, scope, restored):
    # A cancelled version may already have been popped. Reinsert it at
    # restoration with its original priority, never before its effective time.
    arrivals = quotes.assign(start=quotes[["effective_at", "received_at"]].max(axis=1))
    if restored:
        again = arrivals.loc[list(restored)].copy()
        again["start"] = _timestamps(max(row.start, restored[row.rank])
                                     for row in again.itertuples(index=False))
        arrivals = pd.concat([arrivals, again], ignore_index=True)
    pending = arrivals.sort_values("start").itertuples(index=False)
    event = next(pending, None)
    identity = attrgetter(*scope)
    heaps = defaultdict(list)
    picks = []
    for line in lines.itertuples(index=False):
        while event is not None and event.start <= line.ordered_at:
            heappush(heaps[identity(event)], -event.rank)
            event = next(pending, None)
        heap = heaps[identity(line)]
        while heap:
            top = -heap[0]
            if top not in cancelled or cancelled[top] > line.ordered_at:
                break
            if top in restored and restored[top] <= line.ordered_at:
                break
            heappop(heap)
        picks.append(-heap[0] if heap else -1)
    # rank is the original RangeIndex label. reindex(-1) inserts a missing
    # row, unlike iloc[-1], which would borrow a real price.
    return quotes.reindex(picks).reset_index(drop=True)


def _lookup(lines, quotes, scope, *, at_order):
    # Rank already orders (effective_at, revision). Visibility can arrive out of order.
    events = quotes.copy()
    events["visible_at"] = events["effective_at"]
    if at_order:
        later = events.received_at > events.effective_at
        events.loc[later, "visible_at"] = events.loc[later, "received_at"]
    events = events.sort_values(["visible_at", "rank"])
    best = events.groupby(scope)["rank"].cummax()
    # An older event received late must not displace a newer effective quote.
    timeline = events.loc[events["rank"] == best].drop_duplicates(scope + ["visible_at"], keep="last")
    return pd.merge_asof(lines, timeline, left_on="ordered_at", right_on="visible_at",
                         by=scope, direction="backward")


def _compare(lines, joined):
    # The age of the price starts at effectiveness, not receipt or correction.
    stale = lines.ordered_at - joined.effective_at > MAX_AGE
    result = joined[["effective_at", "received_at", "revision", "cents"]].copy()
    result["cents"] = result.cents.mask(stale)
    result["delta"] = lines.snapshot_cents - result.cents
    result["status"] = "DIFFERENT"
    result.loc[result.delta == 0, "status"] = "MATCH"
    result.loc[lines.snapshot_cents.isna(), "status"] = "NO_SNAPSHOT"
    result.loc[stale, "status"] = "STALE"
    # A withdrawal competes in both timelines. Its null price is intentional.
    # No old quote can reappear when the 30s price lifetime elapses.
    result.loc[joined.action == "WITHDRAW", "status"] = "WITHDRAWN"
    result.loc[joined.effective_at.isna(), "status"] = "NO_QUOTE"
    return result


def reconcile(orders, prices, reviewed_at, *, require_action=False, cancellations=None,
              require_price_book=False, restorations=None):
    """Compare at order and review. SET publishes cents, WITHDRAW suspends
    pricing for this warehouse/SKU until a higher-priority SET is visible.
    Use require_action=True for withdrawal-aware feeds to reject a missing
    column mapping. Only legacy SET-only feeds should omit the action column.
    Multi-book feeds must set require_price_book=True so dropping the column
    from every input cannot silently enable legacy warehouse/SKU matching.
    For targeted voids, supply a separate cancellations table with the version key
    and cancelled_at (the first instant the void was known to the system).
    Optional restorations repeat that key and add restored_at. Only one
    cancellation interval is allowed per version in this mode.
    """
    if restorations is not None and cancellations is None:
        raise ValueError("restoration requires cancellation history")
    if "cancelled_at" in prices.columns or "restored_at" in prices.columns:
        raise ValueError("pass a separate cancellations table")
    if (require_action or cancellations is not None) and "action" not in prices.columns:
        raise ValueError("missing action column")
    # Never silently discard a book column, including one supplied only on voids.
    frames = [orders, prices] if cancellations is None else [orders, prices, cancellations]
    if restorations is not None:
        frames.append(restorations)
    scoped = require_price_book or any("price_book" in f for f in frames)
    if scoped and not all("price_book" in f for f in frames):
        raise ValueError("missing price_book column")
    scope = SCOPE + ["price_book"] if scoped else SCOPE
    version = VERSION + ["price_book"] if scoped else VERSION
    cut = _instant(reviewed_at)
    lines = _table(orders, LINE + scope, "ordered_at", ["snapshot_cents"])
    quotes = _table(prices, scope, "effective_at", ["revision", "cents"], received_by=cut)
    if lines.duplicated(LINE).any() or (lines.ordered_at > cut).any():
        raise ValueError("duplicate order line or order later than review")
    # Collapse identical re-deliveries to their first receipt *inside* this audit cut.
    quotes = quotes.sort_values("received_at")
    quotes = quotes.drop_duplicates(version + ["action", "cents"], keep="first")
    if quotes.duplicated(version).any():
        raise ValueError("conflicting amounts or actions for one price revision")
    quotes = quotes.sort_values(["effective_at", "revision"]).reset_index(drop=True)
    quotes["rank"] = quotes.index
    lines = lines.sort_values(["ordered_at", *LINE]).reset_index(drop=True)
    cancelled = {} if cancellations is None else _cancellation_times(
        cancellations, quotes, cut, scope, version, reversible=restorations is not None)
    restored = ({} if restorations is None else
                _restoration_times(restorations, quotes, cut, scope, version, cancelled))
    if cancelled:
        selected = _at_order_after_cancellations(lines, quotes, cancelled, scope, restored)
    else:
        selected = _lookup(lines, quotes, scope, at_order=True)
    if cancellations is not None:
        # Evidence at review, not information the buyer had at checkout.
        lines["order_quote_cancelled_at"] = pd.array(
            [cancelled.get(rank, pd.NaT) for rank in selected["rank"]], dtype="datetime64[ns, UTC]")
    if restorations is not None:
        lines["order_quote_restored_at"] = pd.array(
            [restored.get(rank, pd.NaT) for rank in selected["rank"]], dtype="datetime64[ns, UTC]")
    then = _compare(lines, selected)
    # All orders in this view share one review cut. Exclude only versions
    # cancelled by that cut and still match on each order's effective time.
    audit = _compare(lines, _lookup(lines, quotes.drop(index=list(cancelled.keys() - restored.keys())), scope, at_order=False))
    lines["snapshot_missing"] = lines.snapshot_cents.isna()
    lines["reviewed_at"] = cut
    return pd.concat([lines, then.add_prefix("then_"), audit.add_prefix("audit_")], axis=1)
