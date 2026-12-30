"""A void is undone at receipt time, not retroactively at checkout."""
from unittest import TestCase

import pandas as pd

from reconcile import reconcile
from verify_cancellation import example
from verify_replay import at, orders


def verify():
    t = TestCase()
    _, events, voids = example()
    lines = orders([("A", "a", "E", "000042", at(4), 1290),
                    ("B", "a", "E", "000042", at(7), 1190),
                    ("C", "a", "E", "000042", at(8), 1290),
                    ("D", "a", "E", "000042", at(9), 1490)])
    undo = voids.assign(restored_at=at(8))
    before = reconcile(lines.head(2), events, at(7), cancellations=voids, restorations=undo)
    t.assertEqual(before.audit_cents.tolist(), [1190, 1190])
    t.assertTrue(before.order_quote_restored_at.isna().all())
    late = reconcile(lines, events, at(9), cancellations=voids, restorations=undo)
    t.assertEqual(late.then_cents.tolist(), [1290, 1190, 1290, 1490])
    t.assertEqual(late.audit_cents.tolist(), [1290, 1290, 1290, 1490])
    t.assertEqual(late.audit_delta.tolist(), [0, -100, 0, 0])
    t.assertEqual(late.order_quote_restored_at.dropna().tolist(), [at(8), at(8)])
    t.assertEqual(reconcile(lines, events, at(9)).then_cents.iloc[1], 1290)
    print("void at 7, restore at 8: checkout=1290/1190/1290/1490 review=1290/1290/1290/1490")
    print("delete void control: B checkout=1290 instead of 1190, correct review delta=-100")

    for bad in (undo.assign(revision=1), undo.assign(cancelled_at=at(6)),
                undo.assign(restored_at=at(7)), undo.assign(restored_at=at(6)),
                pd.concat([undo, undo.assign(restored_at=at(9))])):
        with t.assertRaises(ValueError):
            reconcile(lines, events, at(9), cancellations=voids, restorations=bad)
    pd.testing.assert_frame_equal(late, reconcile(lines, events, at(9), cancellations=voids,
                                                  restorations=pd.concat([undo, undo])))
    pd.testing.assert_frame_equal(before, reconcile(lines.head(2), events, at(7),
                                                    cancellations=voids, restorations=undo))
    with t.assertRaisesRegex(ValueError, "ambiguous"):
        reconcile(lines, events, at(9), restorations=undo,
                  cancellations=pd.concat([voids, voids.assign(cancelled_at=at(9))]))
    scoped = reconcile(lines.assign(price_book="member"), events.assign(price_book="member"),
                       at(9), cancellations=voids.assign(price_book="member"),
                       restorations=undo.assign(price_book="member"), require_price_book=True)
    t.assertEqual(scoped.then_cents.tolist(), late.then_cents.tolist())
    with t.assertRaises(ValueError):
        reconcile(lines.assign(price_book="member"), events.assign(price_book="member"),
                  at(9), cancellations=voids.assign(price_book="member"),
                  restorations=undo.assign(price_book="retail"), require_price_book=True)
    print("invalid reversals, repeated void and wrong book rejected, duplicate and old cut unchanged")


if __name__ == "__main__":
    verify()
