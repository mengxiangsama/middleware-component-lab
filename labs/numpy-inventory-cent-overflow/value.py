import numpy as np

MAX_BIGINT = int(np.iinfo(np.int64).max)


def inventory_value_cents(units, price_cents) -> int:
    units, price_cents = np.asarray(units), np.asarray(price_cents)
    if units.ndim != 1 or units.shape != price_cents.shape:
        raise ValueError("quantity and price columns must be aligned one-dimensional arrays")
    for values in (units, price_cents):
        if not np.issubdtype(values.dtype, np.integer) or np.any(values < 0):
            raise ValueError("quantity and price must be non-negative integers")
    if not units.size:
        return 0
    quantity_max = int(units.max())
    price_max = int(price_cents.max())
    if quantity_max <= MAX_BIGINT and price_max <= MAX_BIGINT and quantity_max * price_max * units.size <= MAX_BIGINT:
        # Choose the calculation dtype before multiplication, not only after it.
        lines = np.multiply(units, price_cents, dtype=np.int64)
        return int(lines.sum(dtype=np.int64))
    # A conservative maximum can exceed the limit even while the real total fits.
    exact = sum(int(count) * int(price) for count, price in zip(units, price_cents))
    if exact > MAX_BIGINT:
        raise OverflowError("inventory value cannot fit into signed BIGINT cents")
    return exact
