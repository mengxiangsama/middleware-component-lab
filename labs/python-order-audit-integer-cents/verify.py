from decimal import Decimal, getcontext, localcontext
import re

MONEY = re.compile(r"(-?)([0-9]{1,9})[.]([0-9]{2})")


def cents(value):
    match = MONEY.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("expected decimal text with two places and 1–9 integer digits")
    sign, whole, fraction = match.groups()
    result = 100 * int(whole) + int(fraction)
    return -result if sign else result


def audit(receipt_text, booked_lines):
    if not booked_lines:
        raise ValueError("missing booked lines")
    return sum(map(cents, booked_lines)) - cents(receipt_text)


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def rejects(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("invalid amount or batch accepted")


def main():
    booked = ["10000.00", "0.01"]
    receipt = "10000.00"
    before = getcontext().prec
    with localcontext() as ctx:
        ctx.prec = 6
        projected = sum(map(Decimal, booked))
        expect(projected, Decimal("10000.00"))
        expect(audit(receipt, booked), 1)
        expect(audit("10000.01", booked), 0)
        expect(audit("0.01", ["999999999.99", "0.01", "-999999999.99"]), 0)
        expect(audit("0.01", ["-999999999.99", "999999999.99", "0.01"]), 0)
        expect(cents("-0.01"), -1)
        expect(cents("0.00"), 0)
        expect(getcontext().prec, 6)
        print(f"ambient Decimal total {projected} falsely matches receipt {receipt}")
        print("integer cents find +1; corrected receipt and signed cancellation balance")
    expect(getcontext().prec, before)
    for value in ("0.001", "1e2", " 1.00", "1000000000.00", "NaN", "１２.００", 1.0, None):
        rejects(lambda: audit("0.00", [value]))
    rejects(lambda: audit("0.00", []))
    rejects(lambda: audit(None, ["0.00"]))
    print("invalid amounts and missing booked rows rejected")


if __name__ == "__main__":
    main()
