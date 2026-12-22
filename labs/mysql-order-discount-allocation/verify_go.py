"""Compare two independent allocations against the same synthetic quotes."""
from contextlib import closing
import json
import os
from pathlib import Path
from random import Random
import signal
import subprocess
import sys

import pymysql

from verify import interrupt, main
from verify_allocation import freeze, run as verify_base, sql


def fixtures():
    tied = [(10, 51, True), (11, 98, False), (2, 51, True)]
    yield tied, 1, 1
    yield tied, 1, 2
    yield [(10, 50, False), (2, 51, True)], 1, 1
    yield [(2, 0, True), (1, 0, False)], 0, 0
    yield [(2, 10, False), (1, 5, True)], 5, 10
    yield [(2**63-1, 1, False), (2**53+1, 1, True), (2**53, 1, True)], 1, 1
    yield [(2, 999_999_999, True), (10, 1, True)], 999_999_999, 1
    rng = Random(20261222)
    for _ in range(30):
        ids = rng.sample(range(1, 200), rng.randint(1, 12))
        lines = [(i, rng.randrange(200), rng.choice([True, False])) for i in ids]
        coupon = rng.randint(0, sum(g for _, g, eligible in lines if eligible))
        yield lines, coupon, rng.randint(0, sum(g for _, g, _ in lines) - coupon)


def allocate(quotes):
    batch = [
        dict(Lines=[dict(ID=str(i), Gross=g, Eligible=e) for i, g, e in lines],
             Coupon=coupon, Promo=promo)
        for lines, coupon, promo in quotes
    ]
    output = subprocess.run([os.environ["LAB_SHARE_CHECK"]], check=True,
                            input=json.dumps(batch), text=True, capture_output=True, timeout=10)
    parts = json.loads(output.stdout)
    assert len(parts) == len(batch)
    return parts


def run(cfg, data):
    # Also check rollback and replay after the source quote changes.
    verify_base(cfg, data)
    valid = list(fixtures())
    invalid = [
        ([(2, 1, False)], 1, 0),
        ([(2, 5, True)], 4, 2),
        ([(2, 5, True)], -1, 0),
        ([(2, 1, True), (10, 1_000_000_000, True)], 0, 0),
        ([], 0, 0),
    ]
    quotes = valid + invalid
    previews = allocate(quotes)
    assert previews == allocate([(lines[::-1], c, p) for lines, c, p in quotes])
    snapshot = """SELECT line_id,gross,coupon_part,promo_part,paid
                  FROM frozen_line WHERE order_id=%s ORDER BY line_id"""
    with closing(pymysql.connect(**cfg)) as db:
        sql(db, "USE discount_lab")
        for n, (lines, coupon, promo) in enumerate(quotes):
            order = n + 100
            sql(db, "INSERT INTO quote_header (id,coupon,promo) VALUES (%s,%s,%s)",
                (order, coupon, promo))
            for line_id, gross, eligible in lines:
                sql(db, "INSERT INTO quote_line VALUES (%s,%s,%s,%s)",
                    (order, line_id, gross, eligible))
            preview = previews[n]
            if n >= len(valid):
                assert preview is None, order
                try:
                    freeze(db, order)
                except ValueError as exc:
                    assert str(exc) == "invalid allocation budget"
                else:
                    raise AssertionError(f"unexpected freeze for {order}")
                assert sql(db, snapshot, (order,)) == ()
                assert sql(db, "SELECT frozen FROM quote_header WHERE id=%s", (order,)) == ((0,),)
                continue

            assert preview and len(preview) == len(lines), order
            expected = tuple((p["ID"], p["Gross"], p["Coupon"], p["Promo"], p["Due"])
                             for p in preview)
            for state in ("FROZEN", "REPLAY"):
                assert freeze(db, order) == state
                actual = tuple((str(i), g, c, p, due)
                               for i, g, c, p, due in sql(db, snapshot, (order,)))
                assert actual == expected, (order, state, actual, expected)
            if n < 2:
                print(f"promo={promo} (id,gross,coupon,promo,due)={actual}")
    print(f"Go vs MySQL: {len(valid)} matched including replay and reversed preview, "
          f"{len(invalid)} rejected on both sides with no snapshot")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
