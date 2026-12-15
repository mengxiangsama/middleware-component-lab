"""Test only on private loopback servers started by the repository harness."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
import signal
import sys
import time

import pymysql

from hold import Receipt, change, lock_stock, lookup, now_ms, refresh, release_due
from verify import execute, interrupt, main, tx
from verify_trim import isolated_redis


def blocked_edits(cfg, observer, sku, requests, *, until_ms=None):
    """Observe all competing connections queued behind a test-only stock lock."""
    def submit(connection, request):
        with closing(connection):
            return change(connection, sku, *request)

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        with closing(pymysql.connect(**cfg)) as blocker, tx(blocker):
            lock_stock(blocker, sku)
            waiting = {}
            for request in requests:
                conn = pymysql.connect(**cfg)
                execute(conn, "SET SESSION innodb_lock_wait_timeout=10")
                waiting[conn.thread_id()] = pool.submit(submit, conn, request)
            limit = time.monotonic() + 4
            while True:
                threads = execute(observer, """
                    SELECT r.PROCESSLIST_ID FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE b.PROCESSLIST_ID=%s
                """, (blocker.thread_id(),))
                if set(waiting) <= {row[0] for row in threads}:
                    break
                if time.monotonic() >= limit:
                    raise AssertionError("missing InnoDB wait")
                time.sleep(0.02)
            if until_ms is not None:
                assert now_ms(observer) < until_ms
                while now_ms(observer) < until_ms:
                    if time.monotonic() >= limit + 2:
                        raise AssertionError("deadline not reached")
                    time.sleep(0.03)
        return [future.result(timeout=5) for future in waiting.values()]


def exercise(cfg, data, server, cli, root):
    with closing(pymysql.connect(**cfg)) as db, isolated_redis(server, cli, root) as redis:
        engine, directory, address = execute(db, "SELECT VERSION(),@@datadir,@@bind_address")[0]
        assert engine == "8.0.46" and Path(directory) == data and address == "127.0.0.1"
        assert execute(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        assert version("PyMySQL") == "1.1.2"
        execute(db, "CREATE DATABASE cart_lab")
        execute(db, "USE cart_lab")
        cfg = dict(cfg, database="cart_lab")
        for ddl in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if ddl.strip():
                execute(db, ddl)
        execute(db, "INSERT INTO stock VALUES (42,5,5),(55,6,6)")
        print("PASS MySQL 8.0.46 InnoDB + Redis 7.4.12 + PyMySQL 1.1.2")

        def check(sku, free, holds, receipts):
            total, available = execute(db, "SELECT total,free_qty FROM stock WHERE sku=%s", (sku,))[0]
            actual = execute(db, """
                SELECT member_id,hold_id,qty,revision FROM cart_hold
                WHERE sku=%s AND active=1 ORDER BY member_id
            """, (sku,))
            assert available == free and actual == holds, (available, actual)
            assert total == available + sum(row[2] for row in actual)
            assert execute(db, "SELECT COUNT(*) FROM edit_receipt WHERE sku=%s", (sku,)) == ((receipts,),)

        def display(sku, value, deadline):
            assert redis("HGET", "cart:view:7", sku) == value
            assert redis("HPEXPIRETIME", "cart:view:7", "FIELDS", 1, sku) == [deadline]
            assert redis("HGET", "cart:view:7", "ordinary") == "keep"

        redis("HSET", "cart:view:7", "ordinary", "keep")
        create = (42, 7, b"open", 101, 0, 1)
        status, original = change(db, *create)
        assert status == "ACCEPTED" and change(db, *create) == ("REPLAY", original)
        deadline = original.expires_ms
        assert change(db, 42, 8, b"open", 102, 0, 2)[0] == "ACCEPTED"
        assert change(db, 42, 7, b"second", 103, 0, 1)[0] == "HOLD_CONFLICT"
        assert change(db, 42, 8, b"wrong", 101, 1, 1)[0] == "STALE_HOLD"
        assert change(db, 42, 7, b"large", 101, 1, 4)[0] == "INSUFFICIENT"
        before = ((7, 101, 1, 1), (8, 102, 2, 1))
        check(42, 2, before, 2)
        refresh(db, redis, 42, 7)
        display(42, "101|1|1", deadline)
        print("PASS create: 5 = 2 free + 1 + 2 held; wrong member and oversize edit rejected")

        edit = (42, 7, b"edit", 101, 1, 3)
        execute(db, """CREATE TRIGGER fail_receipt BEFORE INSERT ON edit_receipt
                       FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='receipt unavailable'""")
        try:
            change(db, *edit)
        except pymysql.MySQLError as error:
            assert error.args[0] == 1644
        else:
            raise AssertionError("expected receipt failure")
        execute(db, "DROP TRIGGER fail_receipt")
        assert lookup(db, 42, 7, b"edit") is None
        check(42, 2, before, 2)
        display(42, "101|1|1", deadline)
        print("PASS receipt insert failure: stock, quantity, revision and receipt count rolled back")

        # Forget the result after a real commit and skip publishing to the cache.
        with closing(pymysql.connect(**cfg)) as disconnected:
            change(disconnected, *edit)
        check(42, 0, ((7, 101, 3, 2), (8, 102, 2, 1)), 3)
        display(42, "101|1|1", deadline)
        accepted = Receipt(101, 1, 3, 2, deadline)
        assert lookup(db, 42, 7, b"edit") == accepted
        assert lookup(db, 42, 8, b"edit") is None
        assert lookup(db, 55, 7, b"edit") is None
        assert lookup(db, 42, 7, b"EDIT") is None
        check(42, 0, ((7, 101, 3, 2), (8, 102, 2, 1)), 3)
        print("PASS read-only lookup: 3@2 after commit; rollback, other member, SKU and case return no row")
        assert change(db, *edit) == ("REPLAY", accepted)
        for payload in [(101, 1, 2), (101, 2, 3), (102, 1, 3)]:
            assert change(db, 42, 7, b"edit", *payload) == ("KEY_CONFLICT", None)
        assert change(db, 42, 7, b"phone", 101, 1, 2)[0] == "VERSION_CONFLICT"
        # Only the isolated test user. Detect a denied expiry before overwriting the field.
        assert redis("ACL", "SETUSER", "default", "-hpexpireat") == "OK"
        try:
            refresh(db, redis, 42, 7)
        except RuntimeError as error:
            assert "display expiry" in str(error)
        else:
            raise AssertionError("expected rejected refresh")
        finally:
            assert redis("ACL", "SETUSER", "default", "+hpexpireat") == "OK"
        display(42, "101|1|1", deadline)
        check(42, 0, ((7, 101, 3, 2), (8, 102, 2, 1)), 3)
        refresh(db, redis, 42, 7)
        display(42, "101|3|2", deadline)
        print("PASS denied expiry: old display and TTL preserved; repaired from MySQL")
        print("PASS missed refresh: Redis 1@1, MySQL 3@2; replay returns 3@2, changed payload refused")

        assert change(db, 42, 7, b"less", 101, 2, 2) == ("ACCEPTED", Receipt(101, 2, 2, 3, deadline))
        assert redis("HDEL", "cart:view:7", 42) == 1
        assert lookup(db, 42, 7, b"edit") == accepted
        display(42, None, -2)
        assert change(db, *edit) == ("REPLAY", accepted)
        refresh(db, redis, 42, 7)
        display(42, "101|2|3", deadline)
        check(42, 1, ((7, 101, 2, 3), (8, 102, 2, 1)), 4)
        print("PASS decrease: 1 returned; old receipt 3@2, rebuilt display 2@3, original deadline")

        attempts = [(7, b"race", 101, 3, 3), (8, b"race", 102, 1, 3)]
        results = blocked_edits(cfg, db, 42, attempts)
        assert sorted(item[0] for item in results) == ["ACCEPTED", "INSUFFICIENT"]
        winner = next(i for i, result in enumerate(results) if result[0] == "ACCEPTED")
        assert change(db, 42, *attempts[winner]) == ("REPLAY", results[winner][1])
        expected = [((7, 101, 3, 4), (8, 102, 2, 1)), ((7, 101, 2, 3), (8, 102, 3, 2))]
        check(42, 0, expected[winner], 5)
        print("PASS last unit: 2 observed lock waits, 1 accepted, 1 insufficient, 5 held, 0 free")

        _, opened = change(db, 55, 7, b"open", 201, 0, 1, ttl_ms=3000)
        last = (55, 7, b"more", 201, 1, 4)
        _, receipt = change(db, *last)
        assert receipt == Receipt(201, 1, 4, 2, opened.expires_ms)
        refresh(db, redis, 55, 7)
        display(55, "201|4|2", opened.expires_ms)
        assert release_due(db, 55, 7, 201) == 0
        result = blocked_edits(cfg, db, 55, [(7, b"late", 201, 2, 5)], until_ms=opened.expires_ms)
        assert result == [("EXPIRED", None)]
        until = time.monotonic() + 3
        while redis("HGET", "cart:view:7", 55) is not None and time.monotonic() < until:
            time.sleep(0.03)
        display(55, None, -2)
        assert change(db, 55, 7, b"new", 202, 0, 1)[0] == "HOLD_CONFLICT"
        check(55, 2, ((7, 201, 4, 2),), 2)
        print("PASS waited past deadline: EXPIRED; Redis empty while MySQL still holds 4")

        due = execute(db, """SELECT sku,member_id,hold_id FROM cart_hold WHERE active=1
                             AND expires_ms <= FLOOR(UNIX_TIMESTAMP(CURRENT_TIMESTAMP(3))*1000)
                             ORDER BY expires_ms LIMIT 10""")
        assert due == ((55, 7, 201),)
        refresh(db, redis, 55, 7)
        display(55, None, -2)
        assert release_due(db, *due[0]) == 4
        check(55, 6, (), 2)
        assert release_due(db, *due[0]) == 0
        assert change(db, 55, 7, b"reuse", 201, 0, 1)[0] == "HOLD_CONFLICT"
        _, again = change(db, 55, 7, b"new", 202, 0, 1)
        assert release_due(db, *due[0]) == 0
        assert lookup(db, 55, 7, b"more") == receipt
        assert change(db, *last) == ("REPLAY", receipt)
        assert change(db, 55, 7, b"old", 201, 1, 3)[0] == "STALE_HOLD"
        refresh(db, redis, 55, 7)
        display(55, "202|1|1", again.expires_ms)
        check(55, 5, ((7, 202, 1, 1),), 3)
        print("PASS sweep: returned 4 once; old release and 4@2 replay leave new hold 202 at 1@1")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysql, base, library, server, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysql, base, library, exercise=lambda cfg, data: exercise(cfg, data, server, cli, root))
