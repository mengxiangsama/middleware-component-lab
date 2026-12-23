"""Real InnoDB fixture; provider signals are synthetic and pre-validated."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import sys
import time

import pymysql
from verify import main


def setup(cfg):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("CREATE DATABASE lab")
        c.execute("""CREATE TABLE lab.payment (
            id INT PRIMARY KEY, paid INT NOT NULL, held INT NOT NULL, refunded INT NOT NULL,
            CHECK(held >= 0 AND refunded >= 0 AND held + refunded <= paid)
        ) ENGINE=InnoDB""")
        c.execute("""CREATE TABLE lab.refund (
            ref VARBINARY(40) PRIMARY KEY, payment_id INT NOT NULL, cents INT NOT NULL,
            state VARCHAR(16) NOT NULL, provider_ref VARBINARY(40) UNIQUE,
            FOREIGN KEY(payment_id) REFERENCES lab.payment(id)
        ) ENGINE=InnoDB""")
        c.execute("""CREATE TABLE lab.refund_effect (
            ref VARBINARY(40) PRIMARY KEY, cents INT NOT NULL,
            FOREIGN KEY(ref) REFERENCES lab.refund(ref)
        ) ENGINE=InnoDB""")
        for payment in (1, 2, 3):
            db.begin()
            c.execute("INSERT INTO lab.payment VALUES (%s,1000,600,0)", (payment,))
            c.execute("INSERT INTO lab.refund VALUES (%s,%s,600,'SENDING',NULL)", (f"R{payment}", payment))
            db.commit()


def locked(c, payment, ref):
    c.execute("SELECT held,refunded FROM lab.payment WHERE id=%s FOR UPDATE", (payment,))
    balance = c.fetchone()
    c.execute("SELECT payment_id,cents,state,provider_ref FROM lab.refund WHERE ref=%s FOR UPDATE", (ref,))
    row = c.fetchone()
    if balance is None or row is None or row[0] != payment:
        raise ValueError("WRONG_REFUND")
    return balance, row


def transition(c, payment, ref, signal, cents=None, provider_ref=None):
    (held, _), (_, original, state, existing) = locked(c, payment, ref)
    if signal in {"SUBMIT_ACCEPTED", "SUBMIT_TIMEOUT"}:
        if state != "SENDING":
            return "IGNORED_STALE_REPLY"
        next_state = "PROCESSING" if signal == "SUBMIT_ACCEPTED" else "UNKNOWN"
        c.execute("UPDATE lab.refund SET state=%s WHERE ref=%s", (next_state, ref))
        return next_state
    if signal != "VERIFIED_SUCCESS" or cents != original or not provider_ref:
        raise ValueError("WRONG_SETTLEMENT")
    if state == "SUCCEEDED":
        if existing != provider_ref:
            raise ValueError("CONFLICTING_PROVIDER_REFERENCE")
        return "ALREADY_SETTLED"
    if state not in {"SENDING", "UNKNOWN", "PROCESSING"} or held < cents:
        raise ValueError("INVALID_TRANSITION")
    c.execute("UPDATE lab.payment SET held=held-%s,refunded=refunded+%s WHERE id=%s", (cents,cents,payment))
    c.execute("UPDATE lab.refund SET state='SUCCEEDED',provider_ref=%s WHERE ref=%s", (provider_ref,ref))
    c.execute("INSERT INTO lab.refund_effect VALUES (%s,%s)", (ref,cents))
    return "SETTLED"


def apply(cfg, *args, ready=None):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        db.begin()
        if ready:
            ready.set()
        try:
            result = transition(c, *args)
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise


def snapshot(cfg, payment):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("""SELECT r.state,p.held,p.refunded,p.paid-p.held-p.refunded,COUNT(e.ref)
            FROM lab.payment p JOIN lab.refund r ON p.id=r.payment_id
            LEFT JOIN lab.refund_effect e ON r.ref=e.ref WHERE p.id=%s
            GROUP BY r.state,p.held,p.refunded,p.paid""", (payment,))
        return c.fetchone()


def await_lock(c):
    until = time.monotonic()+4
    while time.monotonic() < until:
        c.execute("SELECT COUNT(*) FROM performance_schema.data_lock_waits")
        if c.fetchone()[0]:
            return
        time.sleep(.025)
    raise AssertionError("required real InnoDB lock wait not observed")


def race(cfg, payment, first, second, first_result, second_result):
    with ThreadPoolExecutor(max_workers=1) as pool, closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        db.begin()
        try:
            assert transition(c, *first) == first_result
            entered = Event()
            other = pool.submit(apply, cfg, *second, ready=entered)
            assert entered.wait(2)
            await_lock(c)
            assert snapshot(cfg, payment) == ("SENDING",600,0,400,0)
            db.commit()
        except Exception:
            db.rollback()
            raise
        assert other.result(timeout=6) == second_result
    assert snapshot(cfg, payment) == ("SUCCEEDED",0,600,400,1)
    print(f"real lock wait: {first_result} then {second_result}; settled=600, available=400, effects=1")


def exercise(cfg, _data):
    setup(cfg)
    race(cfg, 1, (1,"R1","VERIFIED_SUCCESS",600,b"P1"), (1,"R1","SUBMIT_TIMEOUT"),
         "SETTLED", "IGNORED_STALE_REPLY")
    assert apply(cfg, 1,"R1","SUBMIT_ACCEPTED") == "IGNORED_STALE_REPLY"
    assert apply(cfg, 1,"R1","VERIFIED_SUCCESS",600,b"P1") == "ALREADY_SETTLED"
    for args in [(1,"R1","VERIFIED_SUCCESS",601,b"P1"),(1,"R1","VERIFIED_SUCCESS",600,b"WRONG"),
                 (1,"R2","VERIFIED_SUCCESS",600,b"P2")]:
        try:
            apply(cfg, *args)
        except ValueError:
            pass
        else:
            raise AssertionError("conflicting settlement accepted")
    assert snapshot(cfg, 1) == ("SUCCEEDED",0,600,400,1)
    race(cfg, 2, (2,"R2","SUBMIT_ACCEPTED"), (2,"R2","VERIFIED_SUCCESS",600,b"P2"),
         "PROCESSING", "SETTLED")
    assert apply(cfg, 3,"R3","SUBMIT_TIMEOUT") == "UNKNOWN"
    assert snapshot(cfg, 3) == ("UNKNOWN",600,0,400,0)
    try:
        apply(cfg, 3,"R3","VERIFIED_SUCCESS",600,b"P1")
    except pymysql.err.IntegrityError as error:
        assert error.args[0] == 1062
    else:
        raise AssertionError("same provider refund attached to a different request")
    assert snapshot(cfg, 3) == ("UNKNOWN",600,0,400,0)
    assert apply(cfg, 3,"R3","VERIFIED_SUCCESS",600,b"P3") == "SETTLED"
    assert snapshot(cfg, 3) == ("SUCCEEDED",0,600,400,1)
    print("unknown holds 600; verified success settles once; wrong amount/reference/order and cross-request duplicate roll back")


if __name__ == "__main__":
    main(*(Path(p) for p in sys.argv[1:]), exercise=exercise)
