"""Verify the legacy controls and a lossless candidate on local Docker."""
from contextlib import closing
from decimal import Decimal, Rounded, localcontext
from pathlib import Path
import subprocess
import sys

if not __debug__:
    raise SystemExit("run without -O to keep verification enabled")

import pymysql

LAB = Path(__file__).resolve().parent
sys.path[:0] = [str(LAB.parents[1] / "scripts"), str(LAB.parent / "mysql-commission-settlement"),
                str(LAB.parent / "clickhouse-visit-pv-uv")]
from lab_mysql_docker import run
from verify_docker import verify as with_clickhouse
from check_price import ch_results, mysql_rows, write
from guard import Rejected, check_stage, load_once, new_stage, prepare


# The approved IDs come from the fixture, not SELECT or the destination.
MANIFEST = (1, 2, 3, 4)
COLUMNS = "event_id,old_price,new_price,price_change"


def snapshot(cfg):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("USE card_price_lab")
        cur.execute("""CREATE TABLE source_price (
            event_id BIGINT PRIMARY KEY, old_price DECIMAL(14,5) NOT NULL,
            new_price DECIMAL(14,5) NOT NULL, price_change DECIMAL(14,5) NOT NULL
        ) ENGINE=InnoDB""")
        cur.executemany("INSERT INTO source_price VALUES (%s,%s,%s,%s)", [
            (1, "12.34010", "12.34990", "0.00980"),
            (2, "12.34000", "12.35000", "0.00980"),  # published change is independent
            (3, "99999999.99990", "99000000.00000", "-999999.99990"),
            (4, "0.00000", "999999.99990", "999999.99990"),
            (5, "12.34019", "12.34990", "0.00971"),
            (6, "100000000.00000", "0", "0"),
            (7, "0", "0", "-1000000.00000"),
            (8, "0", "-0.00010", "0"),
            (9, "1", "2", "0.00981"),
            (10, "0", "0", "1000000.00000"),
            (4294967296, "1", "1", "0"),
        ])
        cur.execute(f"SELECT {COLUMNS} FROM source_price ORDER BY event_id")
        return cur.fetchall()


def rejects(reason, operation, *args):
    try:
        operation(*args)
    except Rejected as exc:
        if str(exc) != reason:
            raise
    else:
        raise AssertionError(f"expected {reason}")


def count(db, table):
    return int(db.query(f"SELECT count() FROM {table}", "TSVRaw"))


def exercise(db, source):
    good = source[:4]
    assert tuple(row[0] for row in good) == MANIFEST
    assert source[4][1:] == tuple(map(Decimal, ("12.34019", "12.34990", "0.00971")))
    # Control: the old conversion accepts a fifth decimal and loses it.
    raw = new_stage(db)
    write(db, raw, source[4:5], 12, 4, 4)
    text = db.query(f"SELECT old_price,new_price,price_change FROM {raw}", "TSVRaw")
    actual = tuple(map(Decimal, text.split()))
    assert actual == tuple(map(Decimal, ("12.3401", "12.3499", "0.0097"))), actual
    print("lossy control: old 12.34019 -> 12.3401, change 0.00971 -> 0.0097")

    # On the tested 22.8 server the two CAST paths below use Decimal64
    # storage. A successful insert need not prove the declared digit budget.
    write(db, raw, source[5:7], 12, 4, 4)
    result = db.query(f"""SELECT old_price,price_change FROM {raw}
                         WHERE event_id IN (6,7) ORDER BY event_id""", "TSVRaw")
    assert tuple(map(Decimal, result.split())) == (100000000, 0, 0, -1000000)
    print("range control: 100000000 and -1000000 stored outside declared digit budgets")

    # Isolate data-contract violations. Every invalid row follows a good
    # one; validating only immediately before each INSERT would be too late.
    target = new_stage(db)
    failures = ["loss of scale", "endpoint range", "change range", "negative endpoint",
                "loss of scale", "change range", "invalid event ID"]
    for row, reason in zip(source[4:], failures, strict=True):
        rejects(reason, load_once, db, target, [good[0], row], [1, row[0]])
    for invalid_id in (False, True, -1, 0, 4294967296):
        rejects("invalid event ID", load_once, db, target,
                [good[0], (invalid_id, *good[1][1:])], [1, 2])
    rejects("duplicate source ID", load_once, db, target, [good[0]] * 2, [1, 2])
    rejects("invalid manifest", load_once, db, target, good, [1, 2, 3, 3])
    rejects("invalid manifest", load_once, db, target, [], [])
    rejects("source IDs differ", load_once, db, target, good[:-1], MANIFEST)
    rejects("source IDs differ", load_once, db, target, good, [1, 2, 3, 5])
    for invalid in (0.1, Decimal("NaN"), Decimal("-Infinity"), None):
        rejects("expected finite Decimal", load_once, db, target,
                [good[0], (2, invalid, *good[1][2:])], [1, 2])
    assert count(db, target) == 0
    print("preflight: invalid amount, ID or manifest rejected; target rows=0")

    wrong = new_stage(db)
    db.query(f"ALTER TABLE {wrong} MODIFY COLUMN old_price Decimal(10,4) SETTINGS mutations_sync=2")
    rejects("wrong columns", load_once, db, wrong, good, MANIFEST)
    assert count(db, wrong) == 0
    # Each INSERT is a separate query. Reject the second event at the
    # server and observe the first one surviving the failed attempt.
    expected = prepare(good, MANIFEST)
    db.query(f"ALTER TABLE {target} ADD CONSTRAINT reject_second CHECK event_id != 2")
    try:
        load_once(db, target, good, MANIFEST)
    except subprocess.CalledProcessError as exc:
        if "reject_second" not in exc.stderr:
            raise RuntimeError("unexpected ClickHouse failure") from None
    else:
        raise AssertionError("server accepted blocked row")
    assert db.query(f"SELECT event_id FROM {target}", "TSVRaw") == "1"
    rejects("target IDs differ", check_stage, db, target, expected)
    rejects("stage not empty", load_once, db, target, good, MANIFEST)
    assert count(db, target) == 1
    print("narrow schema rows=0; CHECK rejected row 2; partial stage remains at 1; append refused")

    fresh = new_stage(db)
    with localcontext() as ctx:
        ctx.prec = 5
        ctx.traps[Rounded] = True
        checked = load_once(db, fresh, good, MANIFEST)
    assert checked == fresh and count(db, fresh) == 4
    # A new extraction may be unordered. A read-only recheck by ID still
    # succeeds and leaves the verified table unchanged.
    check_stage(db, checked, prepare(reversed(good), MANIFEST))
    assert expected[2][1] - expected[2][0] == Decimal("0.0100")
    assert expected[2][2] == Decimal("0.0098")
    assert expected[3] == tuple(map(Decimal, ("99999999.9999", "99000000", "-999999.9999")))
    assert expected[4][2] == Decimal("999999.9999")
    print("fresh stage rows=4; reordered recheck OK; independent change=0.0098 vs difference=0.0100; signed limits preserved")

    duplicate = new_stage(db)
    db.query(f"""INSERT INTO {duplicate} SELECT * FROM {fresh} WHERE event_id != 2
                UNION ALL SELECT * FROM {fresh} WHERE event_id=1""")
    assert count(db, duplicate) == len(good)
    rejects("duplicate target ID", check_stage, db, duplicate, expected)
    swapped = new_stage(db)
    db.query(f"""INSERT INTO {swapped}
                SELECT if(event_id IN (1,2),3-event_id,event_id),old_price,new_price,price_change
                FROM {fresh}""")
    totals = "SELECT count(),uniqExact(event_id),sum(old_price),sum(new_price),sum(price_change) FROM "
    assert db.query(totals + fresh) == db.query(totals + swapped)
    rejects("target value mismatch", check_stage, db, swapped, expected)
    check_stage(db, fresh, expected)
    print("duplicate replacing missing ID and swapped values with identical totals rejected; fresh recheck OK")


def verify(cfg):
    exact, mixed = mysql_rows(cfg, "8.4.")
    source = snapshot(cfg)

    def paired(db):
        ch_results(db, exact, mixed)
        exercise(db, source)

    with_clickhouse(paired)


if __name__ == "__main__":
    run("card-precision", verify)
