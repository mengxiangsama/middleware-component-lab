"""Observe actual InnoDB wait edges for simultaneous loopback first-page requests."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from queue import Queue
from threading import Event
import time

from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS


def wait_edge(db, requester, holder, table):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        rows = db("""
            SELECT l.INDEX_NAME
            FROM performance_schema.data_lock_waits w
            JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            JOIN performance_schema.data_locks l
              ON l.ENGINE=w.ENGINE AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
              AND l.OBJECT_SCHEMA=DATABASE() AND l.OBJECT_NAME=%s
              AND l.LOCK_STATUS='WAITING' AND l.INDEX_NAME='PRIMARY'
        """, (requester, holder, table))
        if rows:
            return
        time.sleep(0.01)
    raise AssertionError(f"no observed wait for {table}.PRIMARY")


def exercise_waits(cfg, db, serve, first_page):
    def count():
        return db("""SELECT (SELECT COUNT(*) FROM activity_snapshot),
                            COUNT(*), COUNT(version) FROM snapshot_receipt""")[0]

    def swap(only_104):
        db("UPDATE candidate SET visible=IF(id=104,%s,%s) WHERE category='promo'",
           (only_104, not only_104))

    class AbortFirst(Exception):
        pass

    def contend(key, *, changed=False, abort=False, timeout=False, drop=False):
        swap(False)
        initial = count()
        ready, release = Event(), Event()
        clients = Queue()

        def hold_snapshot():
            ready.set()
            if not release.wait(7):
                raise AssertionError("writer not released")
            if abort:
                raise AbortFirst()

        def dispatch(conn, viewer, token, category, size):
            first = not ready.is_set()
            if timeout and not first:
                with conn.cursor() as cur:
                    cur.execute("SET SESSION innodb_lock_wait_timeout=1")
            clients.put(conn.thread_id())
            try:
                response = first_page(conn, viewer, token, category, size,
                                      before_receipt=hold_snapshot if first else None)
            except AbortFirst:
                response = 503, {"error": "forced_rollback"}
            # Check transaction state before the handler closes the connection.
            assert not (conn.server_status & SERVER_STATUS_IN_TRANS)
            return response

        with serve(cfg, dispatch) as post, ThreadPoolExecutor(2) as pool:
            writer = pool.submit(post, key, drop=drop)
            try:
                assert ready.wait(5)
                holder = clients.get(timeout=3)
                assert count() == initial
                swap(True)  # Leave only 104 visible while the first transaction is still open.
                follower = pool.submit(post, key, size=2 if changed else 1)
                wait_edge(db, clients.get(timeout=3), holder, "snapshot_receipt")
                assert count() == initial
                if timeout:
                    assert follower.result(timeout=4) == (503, {"error": "lock_timeout"})
                    assert count() == initial
            finally:
                release.set()
            try:
                left = writer.result(timeout=5)
            except http.client.RemoteDisconnected:
                if not drop:
                    raise
                left = None
            right = follower.result(timeout=5)
            expected = [104] if abort else [101, 102, 106]
            [(version, stored)] = db("""
                SELECT r.version,s.ordered_ids FROM snapshot_receipt r
                JOIN activity_snapshot s ON s.version=r.version
                WHERE r.viewer=10 AND r.request_key=%s
            """, (key,))
            assert json.loads(stored) == expected
            page = {"version": version, "ids": expected[:1], "total": len(expected)}
            if abort:
                assert left == (503, {"error": "forced_rollback"}) and right == (201, page)
            else:
                if drop:
                    assert left is None
                else:
                    assert left == (201, page)
                if changed:
                    assert right == (409, {"error": "key_used_for_different_query"})
                elif not timeout:
                    assert right == (200, page)
            assert post(key) == (200, page)
            assert count() == tuple(n + 1 for n in initial)
            outcome = "disconnected" if left is None else left[0]
            print(f"PASS receipt wait {key}: writer={outcome} follower={right[0]} "
                  f"retry=200 ids={page['ids']} total={page['total']} new=1/1")

    def cross_expiry(table, *, stale_control=False):
        # Only this fixture shortens the saved lifetime, using the instance's clock.
        key = table + ("-control" if stale_control else "-fresh")
        connections = Queue()

        def dispatch(conn, viewer, token, category, size):
            with conn.cursor() as cur:
                cur.execute("SELECT UNIX_TIMESTAMP()")
                arrived = cur.fetchone()[0]
            connections.put((conn.thread_id(), arrived))
            if stale_control:
                return first_page(conn, viewer, token, category, size, clock=lambda _: arrived)
            return first_page(conn, viewer, token, category, size)

        with serve(cfg, dispatch) as post, ThreadPoolExecutor(1) as pool:
            code, saved = post(key)
            assert code == 201
            connections.get(timeout=3)
            version = saved["version"]
            db("UPDATE activity_snapshot SET expires_at=UNIX_TIMESTAMP()+4 WHERE version=%s",
               (version,))
            [(cutoff, holder)] = db("SELECT expires_at, CONNECTION_ID() FROM activity_snapshot "
                                    "WHERE version=%s", (version,))
            baseline = count()
            db("START TRANSACTION")
            try:
                if table == "snapshot_receipt":
                    locked = db("SELECT version FROM snapshot_receipt WHERE viewer=10 "
                                "AND request_key=%s FOR UPDATE", (key,))
                else:
                    locked = db("SELECT version FROM activity_snapshot WHERE version=%s FOR UPDATE",
                                (version,))
                assert locked == ((version,),)
                retry = pool.submit(post, key)
                requester, arrived = connections.get(timeout=3)
                assert arrived < cutoff
                wait_edge(db, requester, holder, table)
                assert db("SELECT UNIX_TIMESTAMP()")[0][0] < cutoff
                limit = time.monotonic() + 6
                while db("SELECT UNIX_TIMESTAMP()")[0][0] < cutoff:
                    assert time.monotonic() < limit
                    time.sleep(0.02)
                assert not retry.done()
            finally:
                db("ROLLBACK")
            result = retry.result(timeout=4)
            assert result == ((200, saved) if stale_control else
                              (410, {"error": "refresh_with_new_key"}))
            assert post(key)[0] == 410
            assert count() == baseline
            timing = "arrival control" if stale_control else "after locks"
            print(f"PASS {table} wait past expiry ({timing}): {result[0]}, no replacement")

    contend("same")
    contend("dropped", drop=True)
    contend("resized", changed=True)
    contend("rolled-back", abort=True)
    contend("timeout", timeout=True)
    cross_expiry("activity_snapshot", stale_control=True)
    cross_expiry("snapshot_receipt")
    cross_expiry("activity_snapshot")
