from decimal import Context, Decimal, Inexact, InvalidOperation
import tomllib
import sys

FLOOR = Decimal("0.01")
LIMIT = Decimal("10000")


def threshold_cents(text):
    config = tomllib.loads(text, parse_float=Decimal)
    amount = config["coupon"]["minimum"]
    if type(amount) is int:
        amount = Decimal(amount)
    if type(amount) is not Decimal or not amount.is_finite() or not FLOOR <= amount <= LIMIT:
        raise ValueError("invalid coupon minimum")
    context = Context(prec=12, traps=[Inexact, InvalidOperation])
    try:
        dollars = context.quantize(amount, FLOOR)
    except (Inexact, InvalidOperation) as exc:
        raise ValueError("minimum must be whole cents") from exc
    return int(context.multiply(dollars, Decimal(100)))


def config(literal):
    return f"[coupon]\nminimum = {literal}\n"


raw = tomllib.loads(config("0.29"))["coupon"]["minimum"]
assert int(raw * 100) == 28
active = threshold_cents(config("0.29"))
assert active == 29
assert not (28 >= active) and 29 >= active
assert threshold_cents(config("0.2900")) == 29
assert threshold_cents(config("2")) == 200
for candidate in ("0.291", "nan", "inf", "true", '"0.29"', "0", "10000.01"):
    try:
        active = threshold_cents(config(candidate))
    except ValueError:
        pass
    else:
        raise AssertionError(f"invalid configuration accepted: {candidate}")
    assert active == 29
print(f"Python={sys.version.split()[0]} default-float={int(raw*100)} decimal={active}")
print("28 cents rejected / 29 accepted; rejected 7 invalid updates, old threshold retained")
