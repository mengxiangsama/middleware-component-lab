import unittest

from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from stock import Stock, StockView


ORDERS = st.integers(min_value=1, max_value=5)


class StockMachine(RuleBasedStateMachine):
    @initialize(initial=st.integers(min_value=0, max_value=12))
    def start(self, initial):
        self.initial = initial
        self.stock = Stock(initial)
        self.model: dict[int, tuple[str, int]] = {}

    def count(self, status):
        return sum(units for state, units in self.model.values() if state == status)

    @rule(order=ORDERS, units=st.integers(min_value=-1, max_value=15))
    def reserve(self, order, units):
        available = self.initial - self.count("reserved") - self.count("shipped")
        expected = order not in self.model and 0 < units <= available
        assert self.stock.reserve(order, units) == expected
        if expected:
            self.model[order] = ("reserved", units)

    @rule(order=ORDERS, action=st.sampled_from(("release", "ship")))
    def finish(self, order, action):
        status, units = self.model.get(order, ("unknown", 0))
        expected = status == "reserved"
        perform = self.stock.release if action == "release" else self.stock.ship
        assert perform(order) == expected
        if expected:
            self.model[order] = ("released" if action == "release" else "shipped", units)

    @invariant()
    def stock_matches_order_history(self):
        reserved = self.count("reserved")
        shipped = self.count("shipped")
        available = self.initial - reserved - shipped
        actual = self.stock.view()
        expected = StockView(available, reserved, shipped)
        assert actual == expected, f"actual {actual}, expected {expected}"
        assert actual.available >= 0
        assert actual.available + actual.reserved + actual.shipped == self.initial


TestStockMachine = StockMachine.TestCase
TestStockMachine.settings = settings(
    max_examples=120,
    stateful_step_count=25,
    derandomize=True,
)


class TestStockExample(unittest.TestCase):
    def test_repeated_operations_and_insufficient_stock(self):
        stock = Stock(5)
        self.assertTrue(stock.reserve(1, 3))
        self.assertFalse(stock.reserve(2, 3))
        self.assertTrue(stock.release(1))
        self.assertFalse(stock.release(1))
        self.assertFalse(stock.reserve(1, 1))
        self.assertTrue(stock.reserve(2, 3))
        self.assertTrue(stock.ship(2))
        self.assertFalse(stock.ship(2))
        self.assertFalse(stock.release(2))
        self.assertEqual(stock.view(), StockView(2, 0, 3))
