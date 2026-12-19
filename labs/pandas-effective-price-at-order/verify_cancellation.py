"""Targeted cancellations, checked against independent per-order replay."""
import random

import pandas as pd

from reconcile import reconcile
from verify_replay import at, orders
from verify_withdrawal import check, history


def cancellations(rows):
    return pd.DataFrame(rows, columns=["warehouse", "sku", "effective_at",
                                       "revision", "cancelled_at"], dtype=object)


def example():
    lines = orders([
        ("C1", "a", "E", "000042", at(4), 1290),
        ("C2", "a", "E", "000042", at(7), 1190),
        ("C3", "a", "E", "000042", at(9), 1490),
        ("C4", "a", "W", "000042", at(7), 990),
    ])
    events = history([
        ("E", "000042", at(0), at(0), 1, 1190, "SET"),
        ("E", "000042", at(0), at(2), 2, 1290, "SET"),
        ("E", "000042", at(9), at(3), 1, 1490, "SET"),
        ("W", "000042", at(0), at(1), 2, 990, "SET"),
    ])
    voids = cancellations([("E", "000042", at(0), 2, at(7))])
    return lines, events, voids


def replay():
    lines, events, voids = example()
    original = [x.copy() for x in (lines, events, voids)]
    first = lines.head(1)
    early = reconcile(first, events, at(6), cancellations=voids)
    check(early.order_quote_cancelled_at.isna().all(), "future cancellation leaked")
    pd.testing.assert_frame_equal(early.drop(columns="order_quote_cancelled_at"),
                                  reconcile(first, events, at(6)))
    after = reconcile(first, events, at(7), cancellations=voids)
    check(early.audit_delta.item() == 0 and after.audit_delta.item() == 100, "inclusive cut")
    check(after.then_delta.item() == 0 and after.audit_received_at.item() == at(0), "history")
    check(reconcile(first, events.drop(index=1), at(7)).then_delta.item() == 100,
          "negative control: deletion changed the original view")

    rows = reconcile(lines, events, at(16), cancellations=voids)
    check(rows.then_revision.tolist() == [2, 1, 2, 1], "original visibility")
    check(rows.audit_revision.tolist() == [1, 1, 2, 1], "wrong version removed")
    check(rows.order_quote_cancelled_at.iloc[0] == at(7) and
          rows.order_quote_cancelled_at.iloc[1:].isna().all(), "evidence of the original version")
    check(rows.then_delta.tolist() == [0, 0, 0, 0], "then")
    check(rows.audit_delta.tolist() == [100, 0, 0, 0], "audit")
    for row in rows.itertuples():
        print(f"{row.order_id}/{row.line_id} then={row.then_cents} audit={row.audit_cents} "
              f"delta={row.then_delta}/{row.audit_delta}")
    retransmit = pd.concat([events.iloc[[1]].assign(received_at=at(12)), events.iloc[::-1]])
    retries = pd.concat([voids.assign(cancelled_at=at(10)), voids])
    again = reconcile(lines.iloc[::-1], retransmit, at(16), cancellations=retries)
    pd.testing.assert_frame_equal(rows, again)
    for frame, old in zip((lines, events, voids), original):
        pd.testing.assert_frame_equal(frame, old)
    print("PASS cut 6 -> 7: audit delta 0 -> 100, original delta 0; retries stable")


def boundaries():
    big = 9007199254740993
    events = history([
        ("E", "A", at(0), at(0), 1, 0, "SET"),
        ("E", "A", at(1), at(1), 1, None, "WITHDRAW"),
        ("E", "A", at(2), at(2), big, 900, "SET"),
        ("E", "A", at(2), at(2), big + 1, 1000, "SET"),
        ("E", "A", at(30), at(3), 1, 30, "SET"),
        ("E", "A", at(40), at(40), 1, 49, "SET"),
    ])
    voids = cancellations([
        ("E", "A", at(2), big + 1, at(4)),
        ("E", "A", at(2), big, at(5)),
        ("E", "A", at(1), 1, at(6)),
        ("E", "A", at(30), 1, at(4)),
        ("E", "A", at(0), 1, at(32)),
        ("E", "A", at(40), 1, at(40)),
    ])
    times = (2, 4, 5, 6, 30, 31, 32, 40)
    lines = orders([(str(t), "a", "E", "A", at(t), 0) for t in times])
    rows = reconcile(lines, events, at(40), cancellations=voids)
    check(rows.then_status.tolist() == ["DIFFERENT", "DIFFERENT", "WITHDRAWN", "MATCH",
                                        "MATCH", "STALE", "NO_QUOTE", "NO_QUOTE"], "fallback")
    check(rows.then_revision.iloc[:2].tolist() == [big + 1, big], "integer precision")
    check(rows.then_delta.iloc[3:5].tolist() == [0, 0], "real zero")
    check(rows.then_delta.iloc[[2, 5, 6, 7]].isna().all(), "unavailable price")
    check(rows.audit_status.eq("NO_QUOTE").all() and rows.audit_delta.isna().all(),
          "empty audit view")
    for cut, status in [(5, "WITHDRAWN"), (6, "MATCH")]:
        part = reconcile(lines.iloc[[0]], events, at(cut), cancellations=voids)
        check(part.audit_status.item() == status, "suspension or zero")
    check(reconcile(lines.head(0), events, at(40), cancellations=voids).empty, "no orders")
    print("PASS prior suspension -> zero -> stale -> no quote; pre-effective void and ties")


def time_precision():
    tick = pd.Timedelta(1, "ns")
    moment = at(30) + tick
    lines = orders([("N", label, "E", "A", time, 1290) for label, time in
                    [("a", at(30)), ("b", moment), ("c", moment + tick)]])
    events = history([("E", "A", at(0), at(0), 1, 1190, "SET"),
                      ("E", "A", at(1), at(2), 1, 1290, "SET")])
    voids = cancellations([("E", "A", at(1).tz_convert("UTC"), 1, moment.tz_convert("UTC"))])
    rows = reconcile(lines, events, at(31), cancellations=voids)
    check(rows.then_status.tolist() == ["MATCH", "STALE", "STALE"], "instant of cancellation")
    check(rows.audit_status.tolist() == ["DIFFERENT", "STALE", "STALE"], "30s + 1ns")
    check(rows.order_quote_cancelled_at.iloc[0] == moment and
          rows.order_quote_cancelled_at.iloc[1:].isna().all(), "wrong cancellation receipt")
    print("PASS UTC version key, one nanosecond across cancellation and price expiry")


def rejected_batches():
    lines, events, voids = example()
    expected = reconcile(lines, events, at(16), cancellations=voids)
    unknown = voids.assign(cancelled_at=at(17), revision=9)
    conflict = events.iloc[[1]].assign(received_at=at(17), cents=1230)
    future = pd.concat([events, conflict])
    combined = pd.concat([voids, unknown])
    pd.testing.assert_frame_equal(expected, reconcile(lines, future, at(16), cancellations=combined))
    invalid = [
        (events, combined, "unknown cancellation target"),
        (events, voids.assign(cancelled_at=at(1)), "before first receipt"),
        (events, voids.assign(cancelled_at=None), "timestamp"),
        (events, voids.assign(revision=True), "invalid revision"),
        (events, voids.assign(revision=2.0), "invalid revision"),
        (events, voids.drop(columns="sku"), "version key"),
        (events, voids.assign(action="SET"), "version key"),
        (events.assign(cancelled_at=at(7)), None, "separate cancellations"),
        (events.drop(columns="action"), voids, "missing action"),
        (future, voids, "conflicting amounts"),
    ]
    for quotes, log, reason in invalid:
        try:
            reconcile(lines, quotes, at(17), cancellations=log)
        except ValueError as exc:
            check(reason in str(exc), (reason, str(exc)))
        else:
            raise AssertionError(reason)
    pd.testing.assert_frame_equal(expected, reconcile(lines, events, at(16), cancellations=voids))
    print(f"PASS {len(invalid)} bad batches rejected; late conflict cannot hide behind cancellation")


def oracle():
    """Enumerate all source rows per line without ranking, a heap or asof."""
    rng = random.Random(163)
    scopes = [("E", "001"), ("W", "001"), ("E", "1")]
    log, removed = [], []
    for warehouse, sku in scopes:
        for effective in range(0, 48, 6):
            for version in (1, 2, 3):
                received = rng.randrange(60)
                amount = rng.choice([None, 0, 100, 190])
                action = "WITHDRAW" if amount is None else "SET"
                log.append((warehouse, sku, at(effective), at(received), version, amount, action))
                if rng.randrange(4):
                    removed.append((warehouse, sku, at(effective), version, at(received + rng.randrange(16))))
    rng.shuffle(log)
    rng.shuffle(removed)
    lines = orders([(str(t), str(i), w, sku, at(t), None if t % 7 == 0 else 100)
                    for i, (w, sku) in enumerate(scopes) for t in range(91)])
    checks = 0
    for cutoff in [45, 90, 120]:
        cut = at(cutoff)
        batch = lines[lines.ordered_at <= cut]
        rows = reconcile(batch, history(log), cut, cancellations=cancellations(removed))
        check(len(rows) == len(batch), "line count")
        for row in rows.itertuples():
            for view, known in (("then", row.ordered_at), ("audit", cut)):
                inactive = {key[:4] for key in removed if key[4] <= known}
                options = [(eff, rev, received, value) for w, s, eff, received, rev, value, _ in log
                           if (w, s) == (row.warehouse, row.sku) and eff <= row.ordered_at
                           and received <= known and (w, s, eff, rev) not in inactive]
                revision = effective = receipt = cents = delta = None
                status = "NO_QUOTE"
                if options:
                    effective, revision, receipt, amount = max(options)
                    if amount is None:
                        status = "WITHDRAWN"
                    elif row.ordered_at - effective > pd.Timedelta(seconds=30):
                        status = "STALE"
                    else:
                        cents = amount
                        status = "NO_SNAPSHOT"
                        if pd.notna(row.snapshot_cents):
                            delta = row.snapshot_cents - amount
                            status = "MATCH" if delta == 0 else "DIFFERENT"
                if view == "then":
                    hits = [end for w, s, eff, rev, end in removed
                            if (w, s, eff, rev) == (row.warehouse, row.sku, effective, revision)
                            and end <= cut]
                    trace = row.order_quote_cancelled_at
                    check(trace == min(hits) if hits else pd.isna(trace), ("trace", row))
                actual = [getattr(row, view + "_" + field) for field in
                          ("status", "revision", "effective_at", "received_at", "cents", "delta")]
                actual = [None if pd.isna(x) else x for x in actual]
                check(actual == [status, revision, effective, receipt, cents, delta], (view, row))
                checks += 1
    print(f"PASS {checks} independent checks across three cuts and two views")


if __name__ == "__main__":
    replay()
    boundaries()
    time_precision()
    rejected_batches()
    oracle()
