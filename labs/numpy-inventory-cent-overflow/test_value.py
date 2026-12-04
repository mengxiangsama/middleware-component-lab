import unittest

import numpy as np

from value import MAX_BIGINT, inventory_value_cents


class InventoryValueTest(unittest.TestCase):
    def test_promotion_after_multiplication_is_too_late(self):
        units = np.array([30_000, 2], dtype=np.int32)
        prices = np.array([120_000, 50], dtype=np.int32)
        self.assertEqual(int((units * prices).sum(dtype=np.int64)), -694_967_196)
        self.assertEqual(inventory_value_cents(units, prices), 3_600_000_100)

    def test_guard_catches_overflow_in_final_total(self):
        values = np.array([MAX_BIGINT, 1], dtype=np.int64)
        with self.assertRaisesRegex(OverflowError, "signed BIGINT"):
            inventory_value_cents([1, 1], values)
        self.assertEqual(inventory_value_cents([1, 0], values), MAX_BIGINT)

    def test_reject_implicit_float_negative_or_misaligned_inputs(self):
        for units, prices in (([1.0], [20]), ([1], [-20]), ([1], [20, 30])):
            with self.subTest(units=units, prices=prices), self.assertRaises(ValueError):
                inventory_value_cents(units, prices)
