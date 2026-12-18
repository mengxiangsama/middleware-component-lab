"""Run from the repository root. All data and the abrupt child exits are confined to a temp DB."""
from contextlib import closing, contextmanager
from multiprocessing import get_context
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from chdb.session import Session

from rebuild import (Rejected, audit, build, daily, init, period, publish, query,
                     seal, table_id)
from verify import AGGREGATE, READ_ROLLUP, verify


FIRST = "(1,101,1,'2026-12-17 15:59:59','app',7,1200,1)"
OTHER = "(2,101,1,'2026-12-17 16:00:00','web',7,1900,1)"
CORRECTED = "(1,101,2,'2026-12-17 15:59:59','app',42,1200,1)"
MOVED = "(1,101,3,'2026-12-17 16:00:00','web',42,1500,1)"
DAYS = "2026-12-17\tapp\t1\t1200\t1\n2026-12-18\tweb\t1\t1900\t1"


def add(db, *rows):
    db.query("INSERT INTO pay.history VALUES " + ",".join(rows))


@contextmanager
def refused(db, reason):
    before = table_id(db, "live"), daily(db), period(db)
    try:
        yield
    except Rejected as exc:
        assert str(exc) == reason, exc
    else:
        raise AssertionError(f"not blocked: {reason}")
    assert before == (table_id(db, "live"), daily(db), period(db))


def wrong_identity(db, batch, table):
    # Build the right number of buyers everywhere, but attribute one to a third person.
    db.query(f"CREATE TABLE pay.{table} AS pay.live")
    sql = AGGREGATE.format(source="""(
        SELECT paid_at, channel, toUInt64(if(merchant_id=1,99,buyer_id)) AS buyer_id, amount_cents
        FROM pay.input_2 WHERE revision=2 OR merchant_id=2)""")
    db.query(f"INSERT INTO pay.{table} {sql}")
    assert daily(db, table) == DAYS and period(db, table) == "2\t3100\t2"


def double_load(db, batch, table):
    build(db, batch, table)
    db.query(f"INSERT INTO pay.{table} SELECT * FROM pay.{table}")


def interrupt(path, point, code, manifest):
    def stop(stage):
        if stage == point:
            os._exit(code)  # Abrupt exit without closing the embedded engine or reporting success.
    with closing(Session(path)) as db:
        publish(db, 2, manifest=manifest, checkpoint=stop)


def crash(path, point, code, *, manifest=None):
    process = get_context("spawn").Process(target=interrupt, args=(path, point, code, manifest))
    process.start()
    process.join(40)
    if process.is_alive():
        process.terminate()
        process.join(5)
        raise TimeoutError(point)
    assert process.exitcode == code, process.exitcode
    process.close()


def start(db):
    # Control: the original insert-only example is correct under its original contract.
    assert query(db, """SELECT count() FROM system.server_settings
        WHERE (name='async_load_databases' AND value='0')
           OR (name IN ('tables_loader_foreground_pool_size','tables_loader_background_pool_size')
               AND value='1')""") == "3"
    verify(db)
    db.query("INSERT INTO payment_events SELECT * FROM payment_events WHERE order_id=2")
    assert "2026-11-24\tapp\t4\t7400\t2" in query(db, READ_ROLLUP.format(source="daily_payments")).splitlines()
    print("PASS append-only replay: app 3/5500/2 -> 4/7400/2")

    init(db, window=None)  # original example assumes completeness verified externally
    add(db, FIRST, OTHER)
    add(db, FIRST)
    seal(db, 1)
    add(db, CORRECTED)  # After the frozen input. Do not leak into generation 1.
    assert publish(db, 1) == "published"
    assert daily(db) == DAYS and period(db) == "2\t3100\t1"
    assert query(db, """SELECT sum(buyers) FROM
        (SELECT uniqExactMerge(buyers_state) AS buyers FROM pay.live GROUP BY paid_day,channel)""") == "2"
    print("PASS two merchants, same payment number, replay collapsed, daily buyers sum=2, period 2/3100/1")

    seal(db, 2)
    with refused(db, "daily totals differ"):
        publish(db, 2, prepare=double_load)
    with refused(db, "buyer identities differ"):
        publish(db, 2, prepare=wrong_identity)
    assert query(db, "SELECT max(batch) FROM pay.plans") == "1"
    print("PASS duplicate state and wrong buyer with identical daily AND period totals rejected")
    return table_id(db, "live")


def recover(path, first_id):
    crash(path, "planned", 81)
    with closing(Session(path)) as db:
        assert table_id(db, "live") == first_id and period(db) == "2\t3100\t1"
        second_id = query(db, "SELECT candidate FROM pay.plans WHERE batch=2")
        assert second_id and second_id != first_id
        with refused(db, "resolve pending or unknown release first"):
            publish(db, 3)
        # Even identical contents in a replacement table are not the recorded input.
        db.query("CREATE TABLE pay.copy AS pay.input_2")
        db.query("INSERT INTO pay.copy SELECT * FROM pay.input_2")
        db.query("EXCHANGE TABLES pay.input_2 AND pay.copy")
        with refused(db, "prepared table changed"):
            publish(db, 2)
        db.query("EXCHANGE TABLES pay.input_2 AND pay.copy")
    print("PASS exit 81 before exchange: old report retained, newer plan and replaced input blocked")

    crash(path, "exchanged", 82)
    with closing(Session(path)) as db:
        assert table_id(db, "live") == second_id
        assert publish(db, 2) == "active"
        assert table_id(db, "live") == second_id and daily(db) == DAYS
        assert publish(db, 1) == "stale" and table_id(db, "live") == second_id
        assert period(db) == "2\t3100\t2"
        assert query(db, "SELECT count() FROM pay.plans WHERE batch=2") == "1"
        audit(db, 2, "live")
        db.query("EXCHANGE TABLES pay.input_2 AND pay.copy")
        with refused(db, "released input changed"):
            publish(db, 2)
        db.query("EXCHANGE TABLES pay.input_2 AND pay.copy")
    print("PASS exit 82 after exchange: replay kept UUID, same daily totals, period buyers 1 -> 2")


def revisions(db):
    add(db, MOVED, MOVED)
    add(db, FIRST)
    seal(db, 3)
    assert publish(db, 3) == "published"
    assert daily(db) == "2026-12-18\tweb\t2\t3400\t2" and period(db) == "2\t3400\t2"
    print("PASS midnight + channel + amount correction: old app gone, web 2/3400/2")

    add(db, "(1,101,4,'2026-12-17 16:00:00','web',42,1500,0)", MOVED)
    seal(db, 4)
    assert publish(db, 4) == "published"
    assert daily(db) == "2026-12-18\tweb\t1\t1900\t1"
    add(db, "(2,101,2,'2026-12-17 16:00:00','web',7,1900,0)", OTHER)
    seal(db, 5)
    assert publish(db, 5) == "published"
    assert daily(db) == "" and period(db) == "0\t0\t0"
    assert publish(db, 5) == "active" and publish(db, 4) == "stale"
    print("PASS recording errors withdrawn: 1/1900/1 then empty 0/0/0, no revival")

    add(db, "(2,102,1,'2026-12-17 16:00:00','web',7,18446744073709551615,1)",
        "(2,103,1,'2026-12-17 16:00:00','web',7,1,1)")
    seal(db, 6)
    with refused(db, "amount exceeds UInt64"):
        publish(db, 6)
    add(db, "(2,102,2,'2026-12-17 16:00:00','web',7,500,1)")
    seal(db, 7)
    assert publish(db, 7) == "published" and period(db) == "2\t501\t1"
    add(db, "(1,101,1,'2026-12-17 15:59:59','app',8,1200,1)")
    seal(db, 8)
    with refused(db, "invalid or conflicting revision"):
        publish(db, 8)
    assert publish(db, 7) == "active"
    print("PASS UInt64 overflow blocked, corrected total 501, superseded revision conflict blocked")
    db.query("CREATE TABLE pay.input_9 AS pay.history")
    with refused(db, "missing history"):
        publish(db, 9)
    print("PASS empty input blocked, previous 2/501/1 intact")


def session_path(root):
    # Limit table loading for this embedded test only. Reopen the same data after each exit.
    return (str(Path(root) / "data") +
            "?async_load_databases=0&tables_loader_foreground_pool_size=1&tables_loader_background_pool_size=1")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to enable assertions")
    with TemporaryDirectory(prefix="payment-rebuild-") as root:
        path = session_path(root)
        with closing(Session(path)) as db:
            first_id = start(db)
        recover(path, first_id)
        with closing(Session(path)) as db:
            revisions(db)
    assert not Path(root).exists()
    print("PASS temporary payment database removed")
