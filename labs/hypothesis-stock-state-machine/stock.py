from dataclasses import dataclass


@dataclass(frozen=True)
class StockView:
    available: int
    reserved: int
    shipped: int


class Stock:
    """In-memory reservation service for a single SKU."""

    def __init__(self, initial: int):
        if initial < 0:
            raise ValueError("initial stock cannot be negative")
        self._available = initial
        self._reservations: dict[int, int] = {}
        self._closed: set[int] = set()
        self._shipped = 0

    def reserve(self, order: int, units: int) -> bool:
        if units <= 0 or units > self._available:
            return False
        if order in self._reservations or order in self._closed:
            return False
        self._reservations[order] = units
        self._available -= units
        return True

    def release(self, order: int) -> bool:
        units = self._reservations.pop(order, None)
        if units is None:
            return False
        self._closed.add(order)
        self._available += units
        return True

    def ship(self, order: int) -> bool:
        units = self._reservations.pop(order, None)
        if units is None:
            return False
        self._closed.add(order)
        self._shipped += units
        return True

    def view(self) -> StockView:
        return StockView(
            available=self._available,
            reserved=sum(self._reservations.values()),
            shipped=self._shipped,
        )
