import json
import hashlib
import time
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from pathlib import Path

import pymysql
from verify import interrupt, main


def query(c, sql, args=()):
    with c.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall() if cur.description else None


def check(c, address, selected):
    products = {1: False, 2: True, 3: True}  # trusted server-side SKU fixtures
    restricted = tuple(sku for sku in selected if products[sku])
    if restricted:
        ((version,),) = query(c, "SELECT rev FROM policy WHERE id=1 FOR SHARE")
    else:
        version = None
    rows = query(c, "SELECT rev, province FROM address WHERE member=1 AND id=%s FOR SHARE", (address,))
    if not rows:
        return ("ADDRESS_REQUIRED",), 0
    (addr_rev, province), = rows
    if restricted:
        allowed = query(c, "SELECT 1 FROM allowed WHERE rev=%s AND province=%s FOR SHARE", (version, province))
        if not allowed:
            return ("REGION_DENIED", restricted), 1
    return ("OK", addr_rev, province, version), int(bool(restricted))


def submit(c, key, address, selected, *, commit=True):
    selected = tuple(sorted(selected))
    assert selected and len(set(selected)) == len(selected)
    fingerprint = hashlib.sha256(json.dumps([address, selected]).encode()).hexdigest()
    c.begin()
    try:
        query(c, "SELECT id FROM member_guard WHERE id=1 FOR UPDATE")
        saved = query(c, "SELECT payload_hash, address_rev, province, rule_rev FROM order_receipt WHERE member=1 AND req=%s FOR SHARE", (key,))
        if saved:
            ((old, rev, province, rule),) = saved
            c.rollback()
            return ("REPLAY", rev, province, rule) if old == fingerprint else ("CONFLICT",)
        result, _ = check(c, address, selected)
        if result[0] != "OK":
            c.rollback()
            return result
        _, rev, province, rule = result
        query(c, "INSERT INTO order_receipt VALUES(1,%s,%s,%s,%s,%s)", (key, fingerprint, rev, province, rule))
        for table in ("stock_hold", "coupon_hold", "order_outbox"):
            query(c, f"INSERT INTO {table} VALUES(%s)", (key,))
        if commit:
            c.commit()
        return result
    except BaseException:
        c.rollback()
        raise


def preview(c, addr, items):
    c.begin()
    try:
        return check(c, addr, tuple(sku for sku, selected in items if selected))
    finally:
        c.rollback()


def exercise(cfg, _data):
    with pymysql.connect(**cfg) as init:
        print("MYSQL", query(init, "SELECT VERSION()")[0][0])
        assert query(init, "SELECT VERSION()")[0][0].startswith("8.0.46")
        query(init, "CREATE DATABASE checkout_region")
    cfg = dict(cfg, database="checkout_region")
    with pymysql.connect(**cfg) as owner, pymysql.connect(**cfg) as observer:
        for ddl in (
            "CREATE TABLE member_guard(id INT PRIMARY KEY)",
            "CREATE TABLE policy(id INT PRIMARY KEY,rev INT NOT NULL)",
            "CREATE TABLE allowed(rev INT,province CHAR(2),PRIMARY KEY(rev,province))",
            "CREATE TABLE address(member INT,id INT,rev INT,province CHAR(2),PRIMARY KEY(member,id))",
            "CREATE TABLE order_receipt(member INT,req VARCHAR(32),payload_hash CHAR(64),address_rev INT,province CHAR(2),rule_rev INT NULL,PRIMARY KEY(member,req))",
            *[f"CREATE TABLE {t}(req VARCHAR(32) PRIMARY KEY)" for t in ("stock_hold", "coupon_hold", "order_outbox")],
        ):
            query(owner, ddl + " ENGINE=InnoDB")
        query(owner, "INSERT INTO member_guard VALUES(1)")
        query(owner, "INSERT INTO policy VALUES(1,1)")
        query(owner, "INSERT INTO allowed VALUES(1,'33')")
        query(owner, "INSERT INTO address VALUES(1,7,1,'33'),(1,8,1,'31'),(2,9,1,'33')")

        def effects():
            return tuple(query(observer, f"SELECT COUNT(*) FROM {t}")[0][0]
                         for t in ("order_receipt", "stock_hold", "coupon_hold", "order_outbox"))

        def change(c, sql):
            c.begin()
            query(c, sql)
            c.commit()

        def race(pool, blocker, job):
            ids = Queue()

            def worker():
                with pymysql.connect(**cfg) as conn:
                    query(conn, "SET SESSION innodb_lock_wait_timeout=8")
                    ids.put(query(conn, "SELECT CONNECTION_ID()")[0][0])
                    return job(conn)

            f = pool.submit(worker)
            waiter = ids.get(timeout=4)
            holder = query(blocker, "SELECT CONNECTION_ID()")[0][0]
            until = time.monotonic() + 4
            try:
                while time.monotonic() < until:
                    if query(observer, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                        """, (waiter, holder)):
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError("Expected InnoDB lock wait was not observed")
            finally:
                blocker.commit()
            return f.result(timeout=8)

        assert preview(owner, 7, ((1, True), (2, False))) == (("OK", 1, "33", None), 0)
        assert preview(owner, 7, ((1, True), (2, True), (3, True))) == (("OK", 1, "33", 1), 1)
        assert preview(owner, 8, ((1, True), (2, True), (3, True))) == (("REGION_DENIED", (2, 3)), 1)
        assert submit(owner, "other", 9, (1,)) == ("ADDRESS_REQUIRED",)
        assert effects() == (0, 0, 0, 0)
        print("PREVIEW ordinary_checks=0 mixed_checks=1 affected=(2,3) foreign_address=ADDRESS_REQUIRED")

        with ThreadPoolExecutor(max_workers=1) as pool:
            owner.begin()
            query(owner, "INSERT INTO allowed VALUES(2,'31')")
            query(owner, "UPDATE policy SET rev=2 WHERE id=1")
            assert race(pool, owner, lambda c: submit(c, "policy-first", 7, (1, 2, 3))) == ("REGION_DENIED", (2, 3))
            assert effects() == (0, 0, 0, 0)
            change(owner, "UPDATE policy SET rev=1 WHERE id=1")
            owner.begin()
            query(owner, "UPDATE address SET rev=2,province='31' WHERE id=7 AND member=1")
            assert race(pool, owner, lambda c: submit(c, "address-first", 7, (1, 2))) == ("REGION_DENIED", (2,))
            assert effects() == (0, 0, 0, 0)
            change(owner, "UPDATE address SET rev=3,province='33' WHERE id=7 AND member=1")
            assert submit(owner, "order-first", 7, (1, 2), commit=False) == ("OK", 3, "33", 1)
            assert effects() == (0, 0, 0, 0)
            assert race(pool, owner, lambda c: change(c, "UPDATE policy SET rev=2 WHERE id=1")) is None
            assert submit(owner, "order-first", 7, (2, 1)) == ("REPLAY", 3, "33", 1)
            assert submit(owner, "order-first", 8, (1, 2)) == ("CONFLICT",)
            assert submit(owner, "fresh", 7, (1, 2)) == ("REGION_DENIED", (2,))
            assert effects() == (1, 1, 1, 1)
            assert submit(owner, "new-region", 8, (1, 2), commit=False) == ("OK", 1, "31", 2)
            owner.rollback()
            assert effects() == (1, 1, 1, 1)
        print("RACES policy_first=DENIED address_first=DENIED effects=0/0/0/0")
        print("RACES order_first=OK frozen=address_rev3/province33/rule1 replay=OK mismatch=CONFLICT effects=1/1/1/1")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*map(Path, sys.argv[1:]), exercise=exercise)
