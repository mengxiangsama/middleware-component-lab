"""Reconcile a closed set of signed postings under a low precision caller."""
from decimal import Decimal, Inexact, ROUND_HALF_EVEN, localcontext

from verify import booked_total, earned_credit


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    with localcontext() as ctx:
        ctx.prec = 2
        ctx.rounding = ROUND_HALF_EVEN
        first = earned_credit("123.00")
        second = earned_credit("1.99")
        assert (first, second) == (Decimal("1.23"), Decimal("0.01"))
        print(f"unsafe sum={sum([first, second])} reversal={-first}")
        ctx.clear_flags()
        ctx.traps[Inexact] = True
        reversal = first.copy_negate()
        total = booked_total([first, second])
        net = booked_total([first, second, reversal])
        assert (total, reversal, net) == (Decimal("1.24"), Decimal("-1.23"), second)
        assert booked_total([reversal, second, first]) == net
        assert booked_total([reversal, second]) == Decimal("-1.22")
        assert str(booked_total([])) == str(booked_total([first, reversal])) == "0.00"
        large = earned_credit("9999999999.99")
        batch = booked_total(large for _ in range(1001))
        assert batch == Decimal("100099999989.99")
        for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("0.001"), 0.01):
            try:
                booked_total([first, bad])
            except ValueError:
                continue
            raise AssertionError("invalid posting accepted")
        assert ctx.prec == 2 and not ctx.flags[Inexact]
        print(f"booked={total} reversal={reversal} net={net}")
        print(f"1001 postings={batch} invalid rejected PASS")


if __name__ == "__main__":
    main()
