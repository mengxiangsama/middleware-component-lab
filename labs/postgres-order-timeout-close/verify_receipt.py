"""Synthetic outstanding holds, separate from the damaged working rows."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import psycopg

from paged_close import Batch, Cursor, DeadlockRetry, close_one, require_idle, scan_page
from verify_multi import DUE, HERE, MULTI, add, close, lock_b
from verify_paging import observe_wait, states, stock

ORIGINAL = [("A", 2), ("B", 3)]
RESTORE = "SELECT 1 WHERE restore_and_close(%(order_id)s, %(as_of)s)"


def restore(con, name, ms=6000):
    return close_one(con, name, DUE, ms, close_sql=RESTORE)


def rows(con, name):
    return con.execute("SELECT line_no, sku, units FROM reservation "
                       "WHERE order_id=%s ORDER BY line_no", (name,)).fetchall()


def receipt(con, name, lines):
    for number, (sku, units) in enumerate(lines, 1):
        con.execute("INSERT INTO hold_receipt VALUES (%s,%s,%s,%s)",
                    (name, number, sku, units))


def missing(con, name, *, due=DUE):
    add(con, name, ORIGINAL, due=due)
    receipt(con, name, ORIGINAL)
    con.execute("DELETE FROM reservation WHERE order_id=%s AND line_no=2", (name,))


def demonstrate_gap(con):
    add(con, "bad", [("A", 4), ("B", 1)])
    with con.transaction(force_rollback=True):
        assert con.execute("SELECT close_expired('bad', %s)", (DUE,)).fetchone() == (True,)
        assert stock(con) == {"A": 14, "B": 21}
    assert states(con)["bad"] == "PENDING" and stock(con) == {"A": 10, "B": 20}
    print("CONTROL 2 lines / 5 units: wrong A=14 B=21 instead of 12/23; rolled back")


def quarantine(worker, observer):
    receipt(observer, "bad", ORIGINAL)
    missing(observer, "gap")
    missing(observer, "mixed")
    observer.execute("UPDATE reservation SET units=7 WHERE order_id='mixed'")
    add(observer, "none", ORIGINAL)
    add(observer, "partial", ORIGINAL)
    receipt(observer, "partial", ORIGINAL[:1])
    add(observer, "swapped", [("B", 3), ("A", 2)])
    receipt(observer, "swapped", ORIGINAL)
    add(observer, "extra", ORIGINAL)
    receipt(observer, "extra", ORIGINAL)
    observer.execute("INSERT INTO reservation VALUES ('extra',3,'B',1)")
    split = [("B", 1), ("A", 2), ("A", 1)]
    add(observer, "valid", split)
    receipt(observer, "valid", split)

    invalid = ("bad", "extra", "gap", "mixed", "none", "partial", "swapped")
    events = []
    policy = DeadlockRetry(observe=lambda *event: events.append(event))
    page = scan_page(worker, Cursor(DUE), page_size=7, close_sql=MULTI, deadlock_retry=policy)
    assert page == Batch((), (), (), Cursor(DUE, (DUE, "swapped")), invalid)
    assert not events and stock(observer) == {"A": 10, "B": 20}
    assert scan_page(worker, page.resume, close_sql=MULTI) == Batch(("valid",), (), (), None)
    assert close(worker, "valid") == "unchanged"
    assert stock(observer) == {"A": 13, "B": 21}
    print("PASS review=7, no deadlock retries, next page valid split CLOSED once A=13 B=21")

    for name in invalid:
        if name == "gap":
            continue
        before = rows(observer, name)
        try:
            restore(worker, name)
        except psycopg.DatabaseError as exc:
            assert exc.sqlstate == "P7501"
        else:
            raise AssertionError(f"untrusted repair for {name}")
        require_idle(worker)
        assert rows(observer, name) == before and states(observer)[name] == "PENDING"
        assert stock(observer) == {"A": 13, "B": 21}
    print("PASS 6 refused repairs, including conflicting first line + missing second; no insert left")


def retry_and_race(gate, worker, replay, observer, pool):
    with gate.transaction():
        lock_b(gate)
        assert restore(worker, "gap", 100) == "deferred"
        assert rows(observer, "gap") == [(1, "A", 2)]
        assert states(observer)["gap"] == "PENDING" and stock(observer) == {"A": 13, "B": 21}
        observer.execute("SELECT * FROM inventory WHERE sku='A' FOR UPDATE NOWAIT")
        first = pool.submit(restore, worker, "gap")
        observe_wait(observer, first, worker.info.backend_pid, gate.info.backend_pid)
        second = pool.submit(close, replay, "gap")
        observe_wait(observer, second, replay.info.backend_pid, worker.info.backend_pid)
        assert rows(observer, "gap") == [(1, "A", 2)]
    assert first.result(timeout=7) == "closed" and second.result(timeout=7) == "unchanged"
    assert restore(worker, "gap") == "unchanged"
    assert rows(observer, "gap") == [(1, "A", 2), (2, "B", 3)]
    assert states(observer)["gap"] == "CLOSED" and stock(observer) == {"A": 15, "B": 24}
    print("PASS timeout undid insert and release; repair vs scanner CLOSED once A=15 B=24")

    missing(observer, "paid")
    with gate.transaction():
        lock_b(gate)
        assert restore(worker, "paid", 100) == "deferred"
        assert states(observer)["paid"] == "PENDING" and rows(observer, "paid") == [(1, "A", 2)]
        assert stock(observer) == {"A": 15, "B": 24}
    with gate.transaction():
        assert gate.execute("UPDATE orders SET status='PAID' "
                            "WHERE id='paid' AND status='PENDING'").rowcount == 1
        waiting = pool.submit(restore, worker, "paid")
        observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
    assert waiting.result(timeout=7) == "unchanged" and states(observer)["paid"] == "PAID"
    assert close(replay, "paid") == "unchanged"
    missing(observer, "later", due=DUE + timedelta(microseconds=1))
    assert restore(worker, "later") == "unchanged" and states(observer)["later"] == "PENDING"
    assert rows(observer, "paid") == rows(observer, "later") == [(1, "A", 2)]
    assert stock(observer) == {"A": 15, "B": 24}
    print("PASS timeout then payment won retry, future order untouched A=15 B=24")


def change_while_waiting(gate, worker, observer, pool):
    # A legacy writer obeys the order lock but commits a wrong SKU. The
    # candidate read was valid, so a check only at scan time would miss it.
    add(observer, "late-edit", ORIGINAL)
    receipt(observer, "late-edit", ORIGINAL)
    add(observer, "neighbor", [("B", 1)])
    receipt(observer, "neighbor", [("B", 1)])
    cursor = Cursor(DUE, (DUE, "gap"))
    with gate.transaction():
        gate.execute("SELECT id FROM orders WHERE id='late-edit' FOR UPDATE")
        gate.execute("UPDATE reservation SET sku='A' WHERE order_id='late-edit' AND line_no=2")
        assert rows(observer, "late-edit") == [(1, "A", 2), (2, "B", 3)]
        waiting = pool.submit(scan_page, worker, cursor, page_size=3, lock_ms=6000, close_sql=MULTI)
        observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
    result = waiting.result(timeout=7)
    assert result == Batch(("neighbor",), (), (), Cursor(DUE, (DUE, "neighbor")), ("late-edit", "mixed"))
    assert rows(observer, "late-edit") == [(1, "A", 2), (2, "A", 3)]
    assert states(observer)["late-edit"] == "PENDING" and states(observer)["neighbor"] == "CLOSED"
    assert stock(observer) == {"A": 15, "B": 25}
    print("PASS wrong SKU committed while waiting: review late-edit, neighbor CLOSED A=15 B=25")


def prior_release_race(gate, worker, observer, pool):
    for name in ("early", "normal"):
        add(observer, name, ORIGINAL)
        receipt(observer, name, ORIGINAL)
    before = stock(observer)
    # A separate schema keeps the whole scan to these two orders.
    with gate.transaction():
        locked = gate.execute("SELECT id FROM orders WHERE id='early' AND status='PENDING' FOR UPDATE")
        assert locked.fetchone() == ("early",)
        gate.execute("INSERT INTO prior_release VALUES ('rel-1','early',1,1)")
        gate.execute("UPDATE inventory SET available=available+1 WHERE sku='A'")
        waiting = pool.submit(scan_page, worker, Cursor(DUE), page_size=3,
                              lock_ms=6000, close_sql=MULTI)
        observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
        assert stock(observer) == before
    assert waiting.result(timeout=7) == Batch(("normal",), (), (), None, ("early",))
    assert stock(observer) == {"A": 13, "B": 23}
    assert states(observer) == {"early": "PENDING", "normal": "CLOSED"}
    print("PASS prior A=1 committed while waiting: early review, normal CLOSED A=13 B=23")

    observer.execute("DELETE FROM reservation WHERE order_id='early' AND line_no=2")
    try:
        restore(worker, "early")
    except psycopg.DatabaseError as exc:
        assert exc.sqlstate == "P7501" and "prior release" in str(exc)
    else:
        raise AssertionError("repair would release twice")
    require_idle(worker)
    assert rows(observer, "early") == [(1, "A", 2)]
    assert scan_page(worker, Cursor(DUE), close_sql=MULTI) == Batch((), (), (), None, ("early",))
    assert stock(observer) == {"A": 13, "B": 23}
    print("PASS prior release: repair rolled back, rescan review, unchanged A=13 B=23")

    add(observer, "undo", ORIGINAL)
    receipt(observer, "undo", ORIGINAL)
    with gate.transaction(force_rollback=True):
        assert gate.execute("SELECT id FROM orders WHERE id='undo' AND status='PENDING' "
                            "FOR UPDATE").fetchone() == ("undo",)
        gate.execute("INSERT INTO prior_release VALUES ('rel-2','undo',1,1)")
        gate.execute("UPDATE inventory SET available=available+1 WHERE sku='A'")
        waiting = pool.submit(close, worker, "undo")
        observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
    assert waiting.result(timeout=7) == "closed"
    assert close(worker, "undo") == "unchanged"
    assert stock(observer) == {"A": 15, "B": 26}
    assert observer.execute("SELECT release_id FROM prior_release").fetchall() == [("rel-1",)]
    print("PASS prior release rolled back: undo CLOSED once A=15 B=26")


def pay(con, name):
    # Only decide the local order transition. Keep the payment event for reconciliation.
    try:
        with con.transaction():
            changed = con.execute("UPDATE orders SET status='PAID' "
                                  "WHERE id=%s AND status='PENDING' RETURNING id", (name,))
            return "paid" if changed.fetchone() else "unchanged"
    except psycopg.Error as exc:
        if exc.sqlstate != "P7501":
            raise
        return "review"


def release_one(con, name):
    with con.transaction():
        if not con.execute("SELECT id FROM orders WHERE id=%s AND status='PENDING' "
                           "FOR UPDATE", (name,)).fetchone():
            return False
        con.execute("INSERT INTO prior_release VALUES (%s,%s,1,1)", ("rel-" + name, name))
        con.execute("UPDATE inventory SET available=available+1 WHERE sku='A'")
        return True


def payment_race(gate, worker, observer, pool):
    for name in ("released", "reverted", "paidfirst"):
        add(observer, name, ORIGINAL)
        receipt(observer, name, ORIGINAL)
    assert stock(observer) == {"A": 15, "B": 26}
    for name, rollback in (("released", False), ("reverted", True)):
        with gate.transaction(force_rollback=rollback):
            assert release_one(gate, name)
            waiting = pool.submit(pay, worker, name)
            observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
        if rollback:
            assert waiting.result(timeout=7) == "paid"
            assert pay(worker, name) == "unchanged"
            assert close(worker, name) == "unchanged"
            assert states(observer)[name] == "PAID"
        else:
            assert waiting.result(timeout=7) == "review"
            assert pay(worker, name) == "review"
            try:
                close(worker, name)
            except psycopg.DatabaseError as exc:
                assert exc.sqlstate == "P7501" and "prior release" in str(exc)
            else:
                raise AssertionError("prior release must still block closure")
            assert states(observer)[name] == "PENDING"
        assert stock(observer) == {"A": 16, "B": 26}
    print("PASS prior release committed: payment twice and close review, PENDING A=16 B=26")
    print("PASS prior release rolled back: PAID once, close unchanged A=16 B=26")

    with gate.transaction():
        assert pay(gate, "paidfirst") == "paid"
        waiting = pool.submit(release_one, worker, "paidfirst")
        observe_wait(observer, waiting, worker.info.backend_pid, gate.info.backend_pid)
    assert waiting.result(timeout=7) is False
    assert states(observer)["paidfirst"] == "PAID"
    assert observer.execute("SELECT order_id FROM prior_release ORDER BY 1").fetchall() == [
        ("early",), ("released",)]
    assert stock(observer) == {"A": 16, "B": 26}
    print("PASS payment first: late release skipped, PAID A=16 B=26")


def _decide(con, account, charge, name, amount, currency):
    # Called inside an outer transaction. Claim the transaction key before touching the order.
    inserted = con.execute("""
        INSERT INTO payment_decision VALUES (%s,%s,%s,%s,%s,'review')
        ON CONFLICT (account, charge_id) DO NOTHING RETURNING charge_id
    """, (account, charge, name, amount, currency)).fetchone()
    if not inserted:
        # Separate statement for a fresh READ COMMITTED snapshot after a concurrent insert.
        row = con.execute("""
            SELECT order_id, amount_minor, currency, decision FROM payment_decision
            WHERE account=%s AND charge_id=%s
        """, (account, charge)).fetchone()
        if not row or row[:3] != (name, amount, currency):
            raise ValueError("payment identity conflict")
        return row[3]

    # pay() now uses a savepoint. P7501 rolls back only the order update.
    if pay(con, name) != "paid":
        return "review"  # includes a new charge on an already closed or paid order
    con.execute("UPDATE payment_decision SET decision='paid' WHERE account=%s AND charge_id=%s",
                (account, charge))
    return "paid"


def record_payment(con, account, charge, name, amount, currency):
    """For verified captures with stable channel/merchant scope and integer minor units."""
    require_idle(con)
    if not all(isinstance(x, str) and x.strip() for x in (account, charge, name, currency)):
        raise ValueError("expected nonblank text identifiers")
    if type(amount) is not int or amount <= 0:
        raise ValueError("invalid minor units")
    with con.transaction():
        return _decide(con, account, charge, name, amount, currency)


def durable_review(gate, worker, observer, pool):
    event = ("channel/shop", "007", "released", 1250, "CNY")
    lookup = "SELECT charge_id, order_id, decision FROM payment_decision ORDER BY charge_id"
    try:
        record_payment(worker, event[0], 7, *event[2:])
    except ValueError as exc:
        assert "text identifiers" in str(exc)
    else:
        raise AssertionError("numeric charge ID accepted")
    with gate.transaction(force_rollback=True):
        assert _decide(gate, *event) == "review"
    assert observer.execute(lookup).fetchall() == []
    with gate.transaction():
        assert _decide(gate, *event) == "review"
        other = pool.submit(record_payment, worker, *event)
        observe_wait(observer, other, worker.info.backend_pid, gate.info.backend_pid)
        assert observer.execute(lookup).fetchall() == []
    assert other.result(timeout=7) == "review"
    assert record_payment(observer, *event) == "review"
    assert observer.execute(lookup).fetchall() == [("007", "released", "review")]
    print("PASS concurrent callbacks and lost response: one review for 007, order PENDING")

    add(observer, "fresh", ORIGINAL)
    receipt(observer, "fresh", ORIGINAL)
    for changed in (("fresh", 1250, "CNY"), ("released", 1251, "CNY"), ("released", 1250, "USD")):
        try:
            record_payment(worker, *event[:2], *changed)
        except ValueError as exc:
            assert str(exc) == "payment identity conflict"
        else:
            raise AssertionError("conflicting payment accepted")
    new = (event[0], "008", "fresh", 1250, "CNY")
    with gate.transaction(force_rollback=True):
        assert _decide(gate, *new) == "paid"
    assert states(observer)["fresh"] == "PENDING"
    assert observer.execute(lookup).fetchall() == [("007", "released", "review")]
    assert record_payment(worker, *new) == "paid"
    assert record_payment(observer, *new) == "paid"
    assert record_payment(worker, event[0], "009", *new[2:]) == "review"
    assert record_payment(worker, event[0], "010", "normal", 1250, "CNY") == "review"
    assert observer.execute(lookup).fetchall() == [
        ("007", "released", "review"), ("008", "fresh", "paid"),
        ("009", "fresh", "review"), ("010", "normal", "review")]
    status = states(observer)
    assert (status["released"], status["fresh"], status["normal"]) == ("PENDING", "PAID", "CLOSED")
    assert stock(observer) == {"A": 16, "B": 26}
    print("PASS 3 conflicts rejected, rollback then retry 008 paid once")
    print("PASS second charge 009 and closed order 010: review, stock A=16 B=26")


def check_receipt(config):
    with psycopg.connect(**config, autocommit=True) as setup:
        setup.execute("CREATE SCHEMA released")
        setup.execute("SET search_path TO released")
        setup.execute((HERE / "multi_schema.sql").read_text())
        setup.execute((HERE / "receipt.sql").read_text())
        setup.execute("INSERT INTO inventory VALUES ('A',10),('B',20)")
        setup.execute("CREATE SCHEMA receipts")
        setup.execute("SET search_path TO receipts")
        setup.execute((HERE / "multi_schema.sql").read_text())
        setup.execute("INSERT INTO inventory VALUES ('A',10),('B',20)")
        demonstrate_gap(setup)
        setup.execute((HERE / "receipt.sql").read_text())

    opts = dict(config, autocommit=True, options="-c search_path=receipts -c statement_timeout=9000")
    with (psycopg.connect(**opts) as gate, psycopg.connect(**opts) as worker,
          psycopg.connect(**opts) as replay, psycopg.connect(**opts) as observer,
          ThreadPoolExecutor(max_workers=2) as pool):
        assert worker.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        quarantine(worker, observer)
        retry_and_race(gate, worker, replay, observer, pool)
        change_while_waiting(gate, worker, observer, pool)
        for connection in (gate, worker, observer):
            connection.execute("SET search_path TO released")
        prior_release_race(gate, worker, observer, pool)
        payment_race(gate, worker, observer, pool)
        durable_review(gate, worker, observer, pool)
