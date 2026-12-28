from collections import Counter


def count(rows):
    result = Counter()
    for warehouse, sku, units in rows:
        if (not all(isinstance(key, str) and key.strip() for key in (warehouse, sku))
                or type(units) is not int or units < 0):
            raise ValueError("expected nonnegative integer units and complete key")
        result[warehouse, sku] += units
    return result


def differences(expected, scanned):
    signed = scanned.copy()
    signed.subtract(expected)
    return [(warehouse, sku, units) for (warehouse, sku), units in sorted(signed.items()) if units]


def main():
    expected = count([("north", "001", 7), ("south", "001", 1),
                      ("north", "002", 2), ("west", "003", 2)])
    merged = [("north", "001", 1), ("north", "001", 3), ("south", "001", 4),
              ("north", "002", 2), ("west", "004", 2)]
    scanned = count(merged)
    assert expected.total() == scanned.total() == 12
    assert dict(scanned - expected) == {("south", "001"): 3, ("west", "004"): 2}
    actual = differences(expected, scanned)
    assert actual == [("north", "001", -3), ("south", "001", 3),
                      ("west", "003", -2), ("west", "004", 2)]
    assert differences(expected, count(reversed(merged))) == actual
    assert differences(expected, expected) == []
    assert sum(-v for _, _, v in actual if v < 0) == sum(v for _, _, v in actual if v > 0) == 5
    print("totals equal 12; '-' shows only extras")
    for row in actual:
        print(*row)
    print("signed exceptions: shortage 5, overage 5; balanced key excluded")


if __name__ == "__main__":
    main()
