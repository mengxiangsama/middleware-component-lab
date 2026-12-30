"""Verify the two independent axes of a split-payment audit, including with -O."""
from dataclasses import replace

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd

from payment_lines import CELL, PAYMENT, Seal, audit_payments, read_parts, read_receipts
from verify_replay import at, orders
from verify_withdrawal import check, history


def evidence(batch="B1", *, corrected=False):
    def table(fields, records):
        return pd.DataFrame(records, columns=fields, dtype=object).assign(batch_id=batch, currency="CNY")

    # The same literal payment ID is valid in two channel namespaces.
    card, wallet = ("card", "shop", "007", "1"), ("wallet", "shop", "007", "1")
    receipts = table(PAYMENT + ["order_id", "status", "received_cents"],
                     [(*card, "SUCCESS", 100), (*wallet, "SUCCESS", 97)])
    plan = table(CELL + ["planned_cents"], [
        (*card, "1", 30), (*card, "2", 20), (*card, "3", 50),
        (*wallet, "1", 20), (*wallet, "2", 30), (*wallet, "3", 47),
    ])
    # Two distinct 25-cent records for one cell. Only the first entry is replayed.
    entries = table(CELL + ["entry_id", "entry_cents"], [
        (*card, "1", "c1", 30 if corrected else 29),
        (*card, "2", "c2", 20 if corrected else 21),
        (*card, "3", "c3", 25), (*card, "3", "c4", 25), (*card, "3", "c3", 25),
        (*wallet, "1", "w1", 20 if corrected else 21),
        (*wallet, "2", "w2", 30 if corrected else 29), (*wallet, "3", "w3", 47),
    ])
    return dict(seal=Seal(batch, "SEALED", 2, 6, 7), payments=receipts, plan=plan, entries=entries)


def check_export(run, original):
    header = "batch_id,currency,channel,merchant,payment_id,order_id,status,received_cents\n"
    card = "B1,CNY,card,shop,007,1,SUCCESS,100\n"
    wallet = "B1,CNY,wallet,shop,NA,1,SUCCESS,97\n"
    reject = TestCase().assertRaises
    with TemporaryDirectory() as directory:
        path = Path(directory) / "receipts.csv"

        def parse(text):
            path.write_text(text, encoding="utf-8-sig")
            return read_receipts(path)

        receipts = parse(header + card + wallet + card)
        guessed = pd.read_csv(path)
        check(guessed.payment_id.iloc[0] == 7 and pd.isna(guessed.payment_id.iloc[1]), "inference")
        check(receipts.payment_id.tolist() == ["007", "NA", "007"], "literal IDs")

        def source(name):
            frame = original[name].copy()
            frame.loc[frame.channel == "wallet", "payment_id"] = "NA"
            return frame

        def audit(rows):
            return run(payments=rows, plan=source("plan"), entries=source("entries"),
                       require_all_lines=True)

        # Independent sealed export: A already covers both payments. B is a replay.
        first, second = path.parent / "a.csv", path.parent / "b.csv"
        a = (header + card + wallet).encode("utf-8-sig")
        b = (header + card).encode()
        manifest = [("a.csv", sha256(a).hexdigest()), ("b.csv", sha256(b).hexdigest())]
        first.write_bytes(a)
        second.write_bytes(b)
        audit(read_receipts(first))  # Business totals alone cannot detect B missing.
        reject(ValueError, read_parts, "B1", manifest, [first, first])
        reject(ValueError, read_parts, "B1", manifest, [first, second, path])
        reject(ValueError, read_parts, "B1", manifest * 2, [first, second])
        reject(ValueError, read_parts, "B2", manifest, [first, second])
        retry = path.parent / "retry"
        retry.mkdir()
        changed = retry / second.name
        changed.write_bytes(b.replace(b"100", b"101"))
        reject(ValueError, read_parts, "B1", manifest, [first, second, changed])
        combined = read_parts("B1", manifest, [second, first, second])
        pd.testing.assert_frame_equal(combined, receipts)
        lines, cells = audit(combined)
        print("parts missing/extra/duplicate_manifest/wrong_batch/changed_retry=rejected")
        print("parts restored=2 deliveries=3 rows=3 payments=2")
        check(lines.paid_delta.tolist() == [0, 0, 0], "line totals")
        check(cells.assignment_delta.tolist() == [-1, 1, 0, 1, -1, 0], "allocation")
        check(cells.payment_id.tolist() == ["007"] * 3 + ["NA"] * 3, "payment keys")
        for before, after in zip((lines, cells), audit(parse(header + wallet + card))):
            pd.testing.assert_frame_equal(before, after)
        reject(ValueError, audit, parse(header + card.replace("007", "7") + wallet))
        reject(ValueError, audit, parse(header + card + wallet + card.replace("100", "101")))
        reject(ValueError, audit, parse(header + card))
        for text in (header, header.replace("channel", "merchant") + card,
                     header + card.replace("007", ""), header + card.replace("007", "00\x007"),
                     header + card.replace(",100", ""), header + card.replace(",100", ",100,"),
                     header + '"unfinished'):
            reject(ValueError, parse, text)
        for bad in ("0", "-1", "01", "1.0", "1e2", "１００", "1000000001"):
            reject(ValueError, parse, header + card.replace("100", bad))
        print("CSV inferred=7/missing preserved=007/NA rows=3 receipts=2 replay=same")
        print("CSV line_delta=0/0/0 crossed=4 wrong_id/conflict/missing=rejected")


def check_restored_quotes(run):
    from verify_cancellation import cancellations

    voids = cancellations([("E", "001", at(0), 2, at(8))])
    undo = voids.assign(restored_at=at(9))
    args = dict(cancellations=voids, restorations=undo, require_all_lines=True)
    prior, cells = run(cut=8, **args)
    omitted, _ = run(cut=9, cancellations=voids, require_all_lines=True)
    restored, after = run(cut=9, **args)
    check(prior.audit_delta.tolist() == omitted.audit_delta.tolist() == [0, 0, 0], "void cut")
    check(restored.audit_delta.tolist() == [-10, -10, 0], "restored unit prices")
    check(restored.then_delta.tolist() == [0, 0, 0], "checkout prices")
    fixed = ["gross", "coupon_part", "promo_part", "paid", "posted_cents", "paid_delta"]
    pd.testing.assert_frame_equal(prior[fixed], restored[fixed])
    check(restored.paid.tolist() == [50, 50, 97] and restored.paid_delta.eq(0).all(), "frozen net")
    pd.testing.assert_frame_equal(cells, after)
    check(after.assignment_delta.ne(0).sum() == 4, "crossed payments must remain visible")
    print("restore omitted=0/0/0 supplied=-10/-10/0 checkout=0/0/0")
    print("frozen net=50/50/97 paid_delta=0/0/0 crossed=4")

    # Correct only the journal, not the prices. The two discrepancies are independent.
    fixed_lines, fixed_cells = run(cut=9, **args, **evidence("B2", corrected=True))
    check(fixed_cells.assignment_delta.eq(0).all(), "corrected assignments")
    check(fixed_lines.audit_delta.tolist() == [-10, -10, 0], "unit differences remain")
    with TestCase().assertRaisesRegex(ValueError, "unknown or unordered"):
        run(cut=9, **(args | {"restorations": undo.assign(cancelled_at=at(7))}))
    with TestCase().assertRaisesRegex(ValueError, "restoration requires"):
        run(cut=9, restorations=undo)
    replay, again = run(cut=9, **(args | {"restorations": pd.concat([undo, undo])}))
    pd.testing.assert_frame_equal(restored, replay)
    pd.testing.assert_frame_equal(after, again)
    pd.testing.assert_frame_equal(prior, run(cut=8, **args)[0])
    print("B2 crossed=0 unit_delta=-10/-10/0 invalid links rejected, replay unchanged")


def verify():
    sale = orders([("1", str(i), "E", sku, at(4), price)
                   for i, sku, price in [(1, "001", 51), (2, "001", 51), (3, "002", 49)]])
    sale["quantity"] = [1, 1, 2]
    prices = history([
        ("E", "001", at(0), at(0), 1, 51, "SET"),
        ("E", "001", at(0), at(7), 2, 61, "SET"),
        ("E", "002", at(0), at(0), 1, 49, "SET"),
    ])
    frozen = pd.DataFrame([
        ("1", "1", 51, 1, 0, 50), ("1", "2", 51, 0, 1, 50), ("1", "3", 98, 0, 1, 97),
    ], columns=["order_id", "line_id", "gross", "coupon_part", "promo_part", "paid"])
    frozen = frozen.assign(coupon=1, promo=2)
    original = evidence()
    seal, payments, plan, entries = original.values()

    def run(cut=6, **changes):
        return audit_payments(sale, prices, at(cut), frozen, **(original | changes))

    check_export(run, original)
    check_restored_quotes(run)
    lines, cells = run()
    check(lines.paid_delta.tolist() == [0, 0, 0], "line amounts")
    check(lines.posted_cents.tolist() == [50, 50, 97], "posted totals")
    check(cells.assignment_delta.tolist() == [-1, 1, 0, 1, -1, 0], "crossed payments")
    check(cells.payment_id.tolist() == ["007"] * 6, "payment identity")
    print("B1 receipts=100/97 lines=50/50/97 delta=0/0/0; card=-1/+1/0 wallet=+1/-1/0")
    late, same = run(cut=7)
    check(late.audit_delta.tolist() == [-10, -10, 0], "quote revision")
    pd.testing.assert_frame_equal(cells, same)
    for replay, expected in zip(run(payments=pd.concat([payments, payments]).iloc[::-1],
                                    plan=plan.iloc[::-1], entries=entries.iloc[::-1]), (lines, cells)):
        pd.testing.assert_frame_equal(replay, expected)
    fixed, corrected = run(**evidence("B2", corrected=True))
    check(fixed.batch_id.eq("B2").all() and corrected.assignment_delta.eq(0).all(), "correction")

    def reject(reason, **changes):
        try:
            run(**changes)
        except ValueError as exc:
            check(str(exc) == reason, (str(exc), reason))
            return
        raise AssertionError(reason)

    def change(frame, field, value, row=0):
        copy = frame.astype(object)
        copy.iloc[row, copy.columns.get_loc(field)] = value
        return copy

    closed = evidence("B0", corrected=True)
    closed["plan"]["planned_cents"] = [50, 0, 50, 0, 50, 47]
    closed["entries"]["entry_cents"] = [50, 0, 25, 25, 25, 0, 50, 47]
    _, explicit = run(**closed)
    check(explicit.posted_cents.tolist() == [50, 0, 50, 0, 50, 47], "explicit zeroes")
    reject("different payment or line sets", **(closed | dict(
        seal=replace(closed["seal"], entries=6), entries=closed["entries"].drop(index=1))))
    # Both sources and their declared counts omit the same zero-cent assignment.
    sparse = closed | dict(seal=replace(closed["seal"], cells=5, entries=6),
                           plan=closed["plan"].drop(index=1),
                           entries=closed["entries"].drop(index=1))
    balanced, five = run(**sparse)
    check(len(five) == 5 and five.assignment_delta.eq(0).all()
          and balanced.paid_delta.eq(0).all(), "sparse contract")
    print("B0 sparse: 5 cells, all totals match despite missing card line 2")
    reject("missing payment-line assignment", **sparse, require_all_lines=True)
    reject("invalid coverage policy", **sparse, require_all_lines="false")
    _, restored = run(**closed, require_all_lines=True)
    pd.testing.assert_frame_equal(explicit, restored)
    print("B0 full: rejected 5/6; explicit zero restored, replay stable")

    # A second order has only one line. Never cross its lines with the first order.
    def append_one(frame, **fields):
        return pd.concat([frame, frame.iloc[:1].assign(order_id="2", **fields)], ignore_index=True)

    extra = dict(order_id="2", payment_id="008")
    def append_payment(frame, **fields):
        return pd.concat([frame, frame.iloc[:1].assign(**extra, **fields)], ignore_index=True)

    two_orders = dict(
        payments=append_payment(closed["payments"], received_cents=51),
        plan=append_payment(closed["plan"], planned_cents=51),
        entries=append_payment(closed["entries"], entry_id="c5", entry_cents=51),
        seal=replace(closed["seal"], payments=3, cells=7, entries=8),
    )
    both, seven = audit_payments(
        append_one(sale), prices, at(6),
        append_one(frozen, coupon_part=0, coupon=0, promo=0, paid=51),
        **two_orders, require_all_lines=True)
    check(len(both) == 4 and seven.groupby("order_id").size().to_dict() == {"1": 6, "2": 1}
          and seven.assignment_delta.eq(0).all(), "per-order coverage")
    print("full: two orders, 2x3 + 1x1 = 7 assignments")
    reject("unsealed batch", seal=None)
    reject("invalid columns for planned_cents", plan=None)
    reject("unsealed batch", seal=replace(seal, state="OPEN"))
    reject("wrong batch or currency", entries=entries.assign(batch_id="B2"))
    reject("wrong batch or currency", payments=payments.assign(currency="USD"))
    reject("positive settled payments required", payments=change(payments, "status", "PENDING"))
    reject("invalid payment_id", payments=change(payments, "payment_id", ""))
    reject("invalid entry_cents", entries=change(entries, "entry_cents", True))
    reject("invalid entry_cents", entries=change(entries, "entry_cents", 29.0))
    reject("invalid planned_cents", plan=change(plan, "planned_cents", None))
    reject("conflicting entry_cents", entries=change(entries, "line_id", "1", 4))
    reject("conflicting received_cents", payments=pd.concat([payments, payments[:1].assign(order_id="2")]))
    reject("conflicting planned_cents", plan=pd.concat([plan, plan[:1].assign(planned_cents=31)]))
    reject("incomplete entry_cents", entries=entries.iloc[:-1])
    reject("incomplete planned_cents", plan=plan.iloc[1:])
    reject("different payment or line sets", entries=change(entries, "line_id", "01"))
    reject("different payment or line sets", payments=change(payments, "order_id", "2"))
    reject("receipt differs from planned_cents", plan=change(plan, "planned_cents", 31))
    reject("receipt differs from posted_cents", entries=change(entries, "entry_cents", 30))
    reject("plan differs from frozen lines", plan=change(change(plan, "planned_cents", 31),
                                                         "planned_cents", 19, 1))
    shifted, _ = run(entries=change(change(entries, "entry_cents", 28), "entry_cents", 22, 1))
    check(shifted.paid_delta.tolist() == [-1, 1, 0], "real line error")
    print("B2 corrected; shuffled replays stable; missing, conflicting and unsealed evidence rejected")


if __name__ == "__main__":
    verify()
