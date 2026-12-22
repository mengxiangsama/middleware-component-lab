"""Full-identity checks against a synthetic independent close notice. No prizes or winners."""
from concurrent.futures import ThreadPoolExecutor
import time

import pymysql

from verify_cancelled import exercise as regression
from verify_candidates import candidates, record, round_lock, seal, sql, tx, verified_window

LOW = 2**53
HIGH = LOW + 1
MAX_ID = 2**63 - 1
ROWS = ((1, b"A", LOW), (2, b"B", HIGH), (3, b"C", 30))
EXPECTED = ((LOW, 1, 1, 1), (HIGH, 1, 2, 2))


def rejected(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"invalid input accepted by {fn.__name__}")


def verify(cfg, rid, events=ROWS, cancelled=(ROWS[2],), *, n=2):
    return verified_window(cfg, rid, 3, events=events, cancelled=cancelled, edge="last", n=n)


def legacy(cfg):
    # Direct SQL reproduces the old unvalidated binding on isolated rows only.
    with tx(cfg) as cur:
        cur.executemany("INSERT INTO draw_event VALUES (10,%s,%s,%s)",
                        ((1, b"A", 1.6), (2, b"B", 2)))
        cur.execute("INSERT INTO draw_event VALUES (11,1,%s,%s)", (b"A", float(HIGH)))
        assert sql(cur, "SELECT member_id FROM draw_event WHERE round_id=11") == ((LOW,),)
    assert seal(cfg, 10, 2, cancelled=()) == "sealed"
    assert candidates(cfg, 10, "last", 2) == ((2, 2, 1, 2),)
    assert verified_window(cfg, 10, 2, events=((1, b"A", 1), (2, b"B", 2)),
                           cancelled=(), edge="last", n=2) == ("conflict", None)
    assert record(cfg, 11, 1, b"A", HIGH) == "conflict"
    assert verified_window(cfg, 11, 1, events=((1, b"A", HIGH),),
                           cancelled=(), edge="first", n=1) == ("conflict", None)
    assert candidates(cfg, 11, "last", 1) is None
    print("CONTROL raw 1.6 and 2 -> one member; float(9007199254740993) -> 9007199254740992")
    print("PASS wrong owner blocked before close and on legacy sealed replay; no automatic repair")


def intake(cfg):
    for invalid in (True, 0, -1, 1.6, float(HIGH), MAX_ID + 1, "01", " 1", "1.0", "1e2",
                    "１", "+1", "", str(MAX_ID + 1), None):
        rejected(record, cfg, 12, 1, b"A", invalid)
        rejected(record, cfg, invalid, 1, b"A", 1)
        rejected(seal, cfg, invalid, 0, cancelled=())
        rejected(candidates, cfg, invalid, "last", 2)
        rejected(verify, cfg, invalid)
    for invalid in (True, 0, 1.6, "1", 2**31):
        rejected(record, cfg, 12, invalid, b"A", 1)
    for invalid in (b"", b"X" * 41, "A", None):
        rejected(record, cfg, 12, 1, invalid, 1)
    with tx(cfg) as cur:
        for statement in ("INSERT INTO draw_round VALUES(0,NULL)",
                          "INSERT INTO draw_event VALUES(12,1,'',7)",
                          "INSERT INTO draw_event VALUES(12,1,'A',0)"):
            try:
                cur.execute(statement)
            except pymysql.MySQLError as exc:
                assert exc.args[0] == 3819, exc
            else:
                raise AssertionError("table accepted a zero or empty ID")
        assert not sql(cur, "SELECT 1 FROM draw_event WHERE round_id=12")
    for rid, member in ((LOW, LOW), (HIGH, HIGH), (MAX_ID, MAX_ID)):
        event = b"\xff\x00" + b"x" * 38
        assert record(cfg, str(rid), 1, event, str(member)) == "recorded"
        assert record(cfg, rid, 1, event, member) == "replay"
        assert verified_window(cfg, str(rid), 1, events=[(1, event, member)], cancelled=(),
                               edge="first", n=1) == ("sealed", ((member, 1, 1, 1),))
        assert candidates(cfg, rid, "last", 1) == ((member, 1, 1, 1),)
    print("PASS invalid identities rejected; adjacent BIGINT rounds, signed max and 40-byte event exact")


def manifest(cfg):
    rid = 12
    for row in ROWS[1:]:
        assert record(cfg, rid, *row) == "recorded"
    assert verify(cfg, rid) == ("incomplete", None)
    assert record(cfg, rid, *ROWS[0]) == "recorded"
    for invalid in (None, (), ROWS[:2], [ROWS[0], ROWS[0], ROWS[2]],
                    [ROWS[0], {2: None, b"B": None, HIGH: None}, ROWS[2]],
                    [ROWS[0], (2, b"A", HIGH), ROWS[2]],
                    [ROWS[0], (2, b"B", float(HIGH)), ROWS[2]]):
        rejected(verify, cfg, rid, invalid)
    rejected(verify, cfg, rid, cancelled=[(3, b"C", 30.0)])
    rejected(verify, cfg, rid, n=0)  # rollback even if the close has already been written
    with tx(cfg) as cur:
        assert round_lock(cur, rid) is None
        assert not sql(cur, "SELECT * FROM draw_cancelled WHERE round_id=12")
    swapped = ((1, b"A", HIGH), (2, b"B", LOW), ROWS[2])
    changed_id = (ROWS[0], (2, b"Z", HIGH), ROWS[2])
    for mismatch in (swapped, changed_id):
        assert verify(cfg, rid, mismatch) == ("conflict", None)
    assert candidates(cfg, rid, "last", 2) is None
    assert verify(cfg, rid, ROWS[::-1], [(3, b"C", "30")]) == ("sealed", EXPECTED)
    assert verify(cfg, rid) == ("replay", EXPECTED)
    assert verify(cfg, rid, swapped) == ("conflict", None)
    assert verify(cfg, rid, cancelled=()) == ("conflict", None)
    assert verify(cfg, rid) == ("replay", EXPECTED)
    assert verified_window(cfg, 13, 0, events=(), cancelled=(), edge="last", n=3) == ("sealed", ())

    # A legacy import left a cancellation on an unsealed round.
    for row in ROWS:
        assert record(cfg, 14, *row) == "recorded"
    with tx(cfg) as cur:
        cur.execute("INSERT INTO draw_cancelled VALUES (14,1)")
    assert verify(cfg, 14) == ("conflict", None)
    assert candidates(cfg, 14, "last", 2) is None
    print("PASS equal counts and same member set but swapped positions rejected; replay exact; stale cancellation blocked")


def concurrent_close(cfg):
    for row in ROWS[:2]:
        assert record(cfg, 15, *row) == "recorded"
    with ThreadPoolExecutor(max_workers=1) as pool:
        with tx(cfg) as writer:
            assert round_lock(writer, 15) is None
            first = sql(writer, "SELECT CONNECTION_ID()")[0][0]
            writer.execute("INSERT INTO draw_event VALUES (15,3,'C',30)")
            future = pool.submit(verify, cfg, 15)
            until = time.monotonic() + 5
            with tx(cfg) as observer:
                while not sql(observer, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                          AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                        WHERE b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='draw_round'
                        """, (first,)):
                    if future.done() or time.monotonic() >= until:
                        raise AssertionError("expected verified close to wait for the final event")
                    time.sleep(0.02)
            assert candidates(cfg, 15, "first", 3) is None
        assert future.result(timeout=6) == ("sealed", EXPECTED)
    assert verify(cfg, 15) == ("replay", EXPECTED)
    print("PASS close waited on draw_round; no early list; committed event visible; retry stable")


def exercise(cfg, data):
    regression(cfg, data)
    cfg = dict(cfg, database="candidate_fixture")
    with tx(cfg) as cur:
        cur.executemany("INSERT INTO draw_round (round_id) VALUES (%s)",
                        [(rid,) for rid in (*range(10, 16), LOW, HIGH, MAX_ID)])
    legacy(cfg)
    intake(cfg)
    manifest(cfg)
    concurrent_close(cfg)
