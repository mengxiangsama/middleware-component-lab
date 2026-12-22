"""Freeze real MySQL rows, then replay historical quotes and audit line postings."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import numpy as np
import pandas as pd
import pymysql

from discount_audit import audit_discounted
from verify import interrupt, main
from verify_allocation import run as allocate, sql
from verify_payment_snapshot import verify_split


def at(seconds):
    return pd.Timestamp("2026-12-20T10:00:00+08:00") + pd.Timedelta(seconds=seconds)


def read_frozen(db):
    # One consistent statement. Ignore mutable draft lines even after a replay.
    rows = sql(db, """
        SELECT CAST(f.order_id AS CHAR), CAST(f.line_id AS CHAR),
               f.gross, f.coupon_part, f.promo_part, f.paid, h.coupon, h.promo
          FROM frozen_line f JOIN quote_header h ON h.id = f.order_id
         WHERE h.frozen = TRUE AND h.id IN (1,2,3)
         ORDER BY f.order_id DESC, f.line_id DESC
    """)
    return pd.DataFrame(rows, columns=["order_id", "line_id", "gross", "coupon_part",
                                       "promo_part", "paid", "coupon", "promo"], dtype=object)


def run(cfg, data):
    assert pd.__version__ == "2.2.3" and np.__version__ == "2.2.6"
    allocate(cfg, data)
    with closing(pymysql.connect(database="discount_lab", **cfg)) as db:
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        assert sql(db, "SELECT gross FROM quote_line WHERE order_id=1 AND line_id=1") == ((333,),)
        frozen = read_frozen(db)
        assert len(frozen) == 5 and set(frozen.order_id) == {"1", "2"}

    orders = pd.DataFrame([
        ("1", "3", "E", "002", at(4), 49, 2),
        ("2", "2", "W", "002", at(3), 0, 1),
        ("1", "2", "E", "001", at(4), 51, 1),
        ("1", "1", "E", "001", at(4), 51, 1),
        ("2", "1", "W", "001", at(3), 200, 1),
    ], columns=["order_id", "line_id", "warehouse", "sku", "ordered_at",
                "snapshot_cents", "quantity"], dtype=object)
    prices = pd.DataFrame([
        ("E", "001", at(0), at(0), 1, 51, "SET"),
        ("E", "002", at(0), at(0), 1, 49, "SET"),
        ("W", "001", at(0), at(0), 1, 200, "SET"),
        ("W", "002", at(0), at(0), 1, 0, "SET"),
        ("E", "001", at(0), at(7), 2, 61, "SET"),
        ("E", "002", at(1), at(8), 1, None, "WITHDRAW"),
    ], columns=["warehouse", "sku", "effective_at", "received_at", "revision",
                "cents", "action"], dtype=object)
    postings = pd.DataFrame([
        ("1", "1", 50), ("1", "2", 50), ("1", "3", 97), ("2", "1", 0), ("2", "2", 0)
    ], columns=["order_id", "line_id", "posted_cents"], dtype=object)

    def audit(sale=orders, history=prices, cut=6, allocation=frozen, ledger=postings):
        return audit_discounted(sale, history, at(cut), allocation, ledger).set_index(
            ["order_id", "line_id"]).sort_index()

    # Same order, warehouse and SKU. Only the second line used the member book.
    scoped = orders.assign(price_book="retail")
    scoped.loc[(scoped.order_id == "1") & (scoped.line_id == "2"), "price_book"] = "member"
    catalog = pd.concat([prices.assign(price_book="retail"),
                         prices.iloc[[0]].assign(price_book="member", cents=49)])
    mixed = audit_discounted(scoped, catalog, at(7), frozen, postings, require_price_book=True)
    first = mixed.loc[mixed.order_id == "1"].sort_values("line_id")
    assert first.price_book.tolist() == ["retail", "member", "retail"]
    assert first.then_delta.tolist() == [0, 2, 0]
    assert first.audit_delta.tolist() == [-10, 2, 0]
    assert first.paid_delta.tolist() == [0, 0, 0] and first.paid.sum() == 197
    try:
        audit_discounted(orders, prices, at(7), frozen, postings, require_price_book=True)
    except ValueError as exc:
        assert "missing price_book" in str(exc)
    else:
        raise AssertionError("missing book mapping silently ignored")
    print("retail/member: then [0,2,0], review [-10,2,0], net [0,0,0], due 197")

    clean = audit()
    assert clean.then_delta.tolist() == clean.audit_delta.tolist() == [0] * 5
    assert clean.paid_delta.tolist() == [0] * 5
    assert clean.loc["1"].paid.tolist() == [50, 50, 97]
    assert clean.loc["2"].paid.tolist() == [0, 0]
    late = audit(cut=7)
    assert late.then_delta.tolist() == late.paid_delta.tolist() == [0] * 5
    assert late.audit_delta.tolist() == [-10, -10, 0, 0, 0]
    withdrawn = audit(cut=8)
    assert withdrawn.loc[("1", "3"), "audit_status"] == "WITHDRAWN"
    assert pd.isna(withdrawn.loc[("1", "3"), "audit_delta"])
    assert withdrawn.loc[("1", "3"), "paid_delta"] == 0
    missing = audit(history=prices[prices.sku != "002"])
    assert missing.loc[("1", "3"), "then_status"] == "NO_QUOTE"
    assert pd.isna(missing.loc[("1", "3"), "then_delta"])
    wrong_price = prices.copy()
    wrong_price.at[1, "cents"] = 48
    assert audit(history=wrong_price).loc[("1", "3"), "then_delta"] == 1

    swapped = postings.copy()
    swapped.loc[[0, 1], "posted_cents"] = [49, 51]
    bad = audit(ledger=swapped, cut=7).loc["1"]
    assert bad.posted_cents.sum() == bad.paid.sum() == 197
    assert bad.paid_delta.tolist() == [-1, 1, 0]
    print("pandas 2.2.3: 2 x 49 -> 97 net; then [0,0,0], review [-10,-10,0], net [0,0,0]")
    print("merchandise posted 197 = due 197; line deltas [-1,+1,0]; withdrawn quote unknown")

    def reject(expected, **kwargs):
        try:
            audit(**kwargs)
        except ValueError as exc:
            assert str(exc) == expected, exc
        else:
            raise AssertionError(expected)

    def changed(frame, field, value):
        copy = frame.copy()
        copy.at[0, field] = value
        return copy

    reject("different line sets", ledger=postings.iloc[1:])
    reject("different line sets", allocation=changed(frozen, "order_id", "3"))
    reject("duplicate order line", ledger=pd.concat([postings, postings[:1]]))
    reject("invalid line_id", allocation=changed(frozen, "line_id", None))
    reject("invalid quantity", sale=changed(orders, "quantity", 2**62))
    reject("invalid quantity", sale=changed(orders, "quantity", True))
    reject("invalid posted_cents", ledger=changed(postings, "posted_cents", 50.0))
    reject("invalid snapshot_cents", sale=changed(orders, "snapshot_cents", pd.NA))
    reject("unit times quantity differs from frozen gross", sale=changed(orders, "quantity", 1))
    reject("frozen net mismatch", allocation=changed(frozen, "paid", 1))
    reject("allocation differs from header", allocation=frozen.assign(promo=5))
    pd.testing.assert_frame_equal(clean, audit(sale=orders[::-1], allocation=frozen[::-1],
                                               ledger=postings[::-1]))
    print("invalid evidence blocked; corrected replay stable; zero and free lines preserved")
    verify_split(cfg, read_frozen, orders, prices, at(7))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
