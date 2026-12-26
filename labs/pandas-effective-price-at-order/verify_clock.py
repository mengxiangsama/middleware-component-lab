"""Check the raw timestamp contract before order-price replay."""
from reconcile import reconcile
from verify_replay import at, example


def verify():
    lines, quotes = example()
    late = "2026-12-19T10:00:04.0000000001+08:00"
    invalid = [
        (lines, quotes.assign(received_at=late), at(16)),
        (lines, quotes.assign(effective_at=late), at(16)),
        (lines.assign(ordered_at=late), quotes, at(16)),
        (lines, quotes, late),
        (lines, quotes.assign(received_at="10:00:04Z"), at(16)),
        (lines, quotes.assign(received_at="2026-12-19T10:00:04+08:60"), at(16)),
    ]
    for args in invalid:
        try:
            reconcile(*args)
        except ValueError as exc:
            assert "explicit offset" in str(exc)
        else:
            raise AssertionError("ambiguous timestamp accepted")

    quotes.loc[1, "received_at"] = "2026-12-19T02:00:04.000000001Z"
    fixed = reconcile(lines, quotes, at(16))
    assert list(fixed.then_cents) == [1190, 1190, 1290]
    assert list(fixed.audit_cents) == [1290, 1290, 1490]
    assert fixed.equals(reconcile(lines, quotes, at(16)))
    quotes.loc[1, "received_at"] = "2026-12-19 10:00:04.000000000+08:00"
    exact = reconcile(lines, quotes, at(16))
    assert list(exact.then_cents) == [1290, 1290, 1290]
    print("rejected=6; late 1ns: then=1190 audit=1290; equal: then=1290; replay stable")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    verify()
