"""Real pandas replay and a separate per-line oracle. Run with Python assertions enabled."""
import random
from datetime import timedelta

import pandas as pd

from reconcile import reconcile


def at(seconds):
    return pd.Timestamp("2026-12-19T10:00:00+08:00") + timedelta(seconds=seconds)


def orders(rows):
    return pd.DataFrame(rows, columns=["order_id", "line_id", "warehouse", "sku", "ordered_at",
                                       "snapshot_cents"], dtype=object)


def prices(rows):
    return pd.DataFrame(rows, columns=["warehouse", "sku", "effective_at", "received_at", "revision", "cents"],
                        dtype=object)


def example():
    lines = orders([
        ("O1", "a", "E", "000042", at(4), 1190),
        ("O1", "b", "E", "000042", at(4), 1200),
        ("O2", "a", "E", "000042", at(8), 1290),
    ])
    history = prices([
        ("E", "000042", at(0), at(0), 1, 1190),
        ("E", "000042", at(0), at(7), 2, 1290),
        ("E", "000042", at(5), at(12), 1, 1490),
    ])
    return lines, history


def expect_error(lines, history, cut, message):
    try:
        reconcile(lines, history, cut)
    except ValueError as error:
        assert message in str(error), error
    else:
        raise AssertionError(f"expected rejection: {message}")


def check_example():
    lines, history = example()
    unchanged = lines.copy()
    result = reconcile(lines, history, at(16))
    pd.testing.assert_frame_equal(lines, unchanged)
    assert list(result.then_cents) == [1190, 1190, 1290], "order visibility"
    assert list(result.audit_cents) == [1290, 1290, 1490], "review visibility"
    assert list(result.then_delta) == [0, 10, 0] and list(result.audit_delta) == [-100, -90, -200]
    assert list(result.then_status) == ["MATCH", "DIFFERENT", "MATCH"]
    assert list(result.audit_status) == ["DIFFERENT"] * 3
    assert list(result.then_revision) == [1, 1, 2]
    assert list(result.audit_revision) == [2, 2, 1]
    for row in result.itertuples():
        print(f"{row.order_id}/{row.line_id} snapshot={row.snapshot_cents} "
              f"then={row.then_cents} delta={row.then_delta} "
              f"audit={row.audit_cents} delta={row.audit_delta}")

    early = reconcile(lines, history, at(8))
    assert early.audit_cents.tolist() == [1290, 1290, 1290], "cutoff ignored"
    retry = history.copy()
    retry["received_at"] = at(15)
    replay = reconcile(lines.iloc[::-1], pd.concat([retry, history.iloc[::-1]]), at(16))
    assert list(replay.then_status) == list(result.then_status), "retry moved first receipt"
    pd.testing.assert_frame_equal(result, replay)
    conflict = prices([("E", "000042", at(0), at(17), 2, 999)])
    amended = pd.concat([history, conflict])
    pd.testing.assert_frame_equal(result, reconcile(lines, amended, at(16)))
    expect_error(lines, amended, at(17), "conflicting amounts")
    invalid = pd.concat([history, conflict.assign(cents=-1)])
    pd.testing.assert_frame_equal(result, reconcile(lines, invalid, at(16)))
    expect_error(lines, invalid, at(17), "invalid cents")
    expect_error(pd.concat([lines, lines]), history, at(16), "duplicate order line")
    expect_error(lines, history, at(6), "order later")
    print("PASS replay stable; later conflict excluded until cutoff; conflict and duplicate line rejected")


def check_boundaries():
    big = 2**53 + 1
    lines = orders([
        ("A", "1", "E", "000042", at(30), 0),
        ("B", "1", "E", "000042", at(31), 0),
        ("C", "1", "W", "000042", at(30), big),
        ("D", "1", "E", "42", at(30), 1190),
        ("E", "1", "W", "000042", at(30), None),
        ("F", "1", "E", "000042", at(29), 900),
    ])
    history = prices([
        ("E", "000042", at(0), at(30).tz_convert("UTC"), 2, 0),
        ("W", "000042", at(30), at(30), big, big - 1),
        ("E", "000042", at(32), at(19), 1, 990),
    ])
    out = reconcile(lines, history, at(31)).set_index("order_id")
    assert out.at["A", "then_status"] == "MATCH" and out.at["A", "then_cents"] == 0, "exact receipt"
    assert out.at["B", "then_status"] == out.at["B", "audit_status"] == "STALE", "age from effect"
    assert pd.isna(out.at["B", "then_cents"]) and pd.isna(out.at["B", "then_delta"])
    assert out.at["C", "then_revision"] == big and out.at["C", "then_delta"] == 1
    assert out.at["D", "then_status"] == out.at["D", "audit_status"] == "NO_QUOTE"
    assert out.at["E", "then_status"] == "NO_SNAPSHOT" and pd.isna(out.at["E", "then_delta"])
    assert out.at["F", "then_status"] == "NO_QUOTE" and out.at["F", "audit_cents"] == 0
    missing = reconcile(lines, prices([]), at(31)).set_index("order_id")
    assert missing.then_cents.isna().all()
    assert missing.at["E", "snapshot_missing"] and missing.at["E", "then_status"] == "NO_QUOTE"
    assert reconcile(orders([]), history, at(31)).empty
    expect_error(lines, history.assign(received_at=None), at(31), "explicit offset")
    expect_error(lines.assign(ordered_at="2026-12-19 10:00:00"), history, at(31), "explicit offset")
    expect_error(lines.assign(sku=None), history, at(31), "invalid sku")
    expect_error(lines, history.assign(warehouse=""), at(31), "invalid warehouse")
    expect_error(lines, history.assign(revision=0), at(31), "invalid revision")
    expect_error(lines, history.assign(cents=1.1), at(31), "invalid cents")
    print("PASS true zero at 30s; stale at 31s; no quote, no snapshot and one-cent mismatch distinct")


def check_per_line():
    # One scope also gets an older effective price with a higher revision received late.
    rng = random.Random(2912)
    quotes = [
        ("E", "01", at(0), at(10), 7, 700),
        ("E", "01", at(5), at(6), 1, 800),
        ("E", "01", at(5), at(9), 3, 820),
        ("E", "01", at(5), at(9), 2, 810),
        ("E", "01", at(5), at(11), 4, 830),
    ]
    for scope in (("W", "01"), ("E", "1"), ("W", "1")):
        for effective in range(-5, 55, 3):
            for version in (1, 2, 3):
                quotes.append((*scope, at(effective), at(effective + rng.randint(-6, 16)),
                               version, rng.randint(0, 2000)))
    rng.shuffle(quotes)
    source = [(f"{w}-{sku}-{t}", "a", w, sku, at(t), 1000)
              for w in ("W", "E") for sku in ("01", "1") for t in range(-6, 60)]
    rng.shuffle(source)
    for cut in (at(59), at(80)):
        out = reconcile(orders(source), prices(quotes), cut)
        assert len(out) == len(source)
        for row in out.itertuples():
            for view, known in (("then", row.ordered_at), ("audit", cut)):
                eligible = [q for q in quotes if q[:2] == (row.warehouse, row.sku)
                            and q[2] <= row.ordered_at and q[3] <= known]
                chosen = max(eligible, key=lambda q: (q[2], q[4]), default=None)
                amount = getattr(row, view + "_cents")
                status = getattr(row, view + "_status")
                if chosen is None:
                    assert status == "NO_QUOTE" and pd.isna(amount)
                    continue
                _, _, effect, received, version, cents = chosen
                assert getattr(row, view + "_effective_at") == effect, "effective precedence"
                assert getattr(row, view + "_received_at") == received, "receipt precedence"
                assert getattr(row, view + "_revision") == version
                if row.ordered_at - effect > timedelta(seconds=30):
                    assert status == "STALE" and pd.isna(amount)
                else:
                    assert amount == cents and getattr(row, view + "_delta") == 1000 - cents
    print(f"PASS {len(source)} lines x 2 cutoffs x 2 views = {len(source) * 4} independent checks")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    check_example()
    check_boundaries()
    check_per_line()
