"""Sealed candidate windows with an authoritative cancellation list. No winner selection."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
import signal
import sys
import time

from verify import interrupt, main
from verify_candidates import candidates, record, run, seal, seal_in_tx, sql, tx

# The same event identifiers in different rounds are independent.
D, E, A1, A2, B = EVENTS = (
    (1, b"E1", 40), (2, b"E2", 50), (3, b"E3", 10), (4, b"E4", 10), (5, b"E5", 20),
)
AE = ((10, 2, 3, 4), (50, 1, 2, 2))
AB = ((10, 2, 3, 4), (20, 1, 5, 5))


def stored(cfg, rid):
    with tx(cfg) as cur:
        return sql(cur, """SELECT r.final_seq, COUNT(DISTINCT e.draw_seq),
                           GROUP_CONCAT(c.draw_seq ORDER BY c.draw_seq)
            FROM draw_round r JOIN draw_event e USING (round_id)
            LEFT JOIN draw_cancelled c USING (round_id,draw_seq)
            WHERE r.round_id=%s GROUP BY r.final_seq""", (rid,))[0]


class CancelCommit(Exception):
    pass


def compete(cfg, rid, rollback):
    # Both notices have the same final sequence AND the same number of exclusions.
    ids = Queue()

    def competing_notice():
        with tx(cfg) as cur:
            ids.put(sql(cur, "SELECT CONNECTION_ID()")[0][0])
            return seal_in_tx(cur, rid, 5, cancelled=[D, E])

    with ThreadPoolExecutor(max_workers=1) as threads:
        try:
            with tx(cfg) as writer:
                first = sql(writer, "SELECT CONNECTION_ID()")[0][0]
                assert seal_in_tx(writer, rid, 5, cancelled=[B, D]) == "sealed"
                future = threads.submit(competing_notice)
                second = ids.get(timeout=4)
                deadline = time.monotonic() + 5
                with tx(cfg) as observer:
                    while not sql(observer, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                    """, (second, first)):
                        if future.done() or time.monotonic() > deadline:
                            raise AssertionError("expected to see the second notice blocked")
                        time.sleep(0.02)
                assert stored(cfg, rid) == (None, 5, None)
                assert candidates(cfg, rid, "last", 3) is None
                if rollback:
                    raise CancelCommit
        except CancelCommit:
            assert rollback
        assert future.result(timeout=6) == ("sealed" if rollback else "conflict")

    accepted, rejected = ([E, D], [D, B]) if rollback else ([D, B], [D, E])
    assert seal(cfg, rid, 5, cancelled=accepted) == "replay"
    assert seal(cfg, rid, 5, cancelled=rejected) == "conflict"
    assert stored(cfg, rid) == (5, 5, "1,2" if rollback else "1,5")
    assert candidates(cfg, rid, "last", 3) == (AB if rollback else AE)
    print("PASS rollback: waiting notice sealed 1,2 only; last=A/B" if rollback else
          "PASS commit: waiting notice conflicted, sealed 1,5 only; last=A/E")


def exercise(cfg, data):
    run(cfg, data)  # original regression and schema creation in the private instance
    cfg = dict(cfg, database="candidate_fixture")
    with tx(cfg) as cur:
        datadir = sql(cur, "SELECT @@datadir")[0][0]
        if data is None:
            assert datadir == "/var/lib/mysql/"
        else:
            assert Path(datadir).resolve() == data.resolve()
        cur.executemany("INSERT INTO draw_round (round_id) VALUES (%s)", [(i,) for i in range(4, 10)])
    for rid in range(4, 10):
        for item in reversed(EVENTS):
            if rid == 4 and item == B:
                continue
            assert record(cfg, rid, *item) == "recorded"

    assert seal(cfg, 4, 5, cancelled=[B]) == "incomplete"
    assert candidates(cfg, 4, "last", 3) is None
    assert record(cfg, 4, *B) == "recorded"
    for invalid in (None, [B, B], [(6, b"E6", 40)]):
        try:
            seal(cfg, 4, 5, cancelled=invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid cancellation list accepted")
    for wrong in ([(5, b"E4", 20)], [(5, b"E5", 10)]):
        assert seal(cfg, 4, 5, cancelled=wrong) == "conflict"
    assert stored(cfg, 4) == (None, 5, None)
    print("PASS missing raw E5, absent list, duplicate, out-of-range and identity mismatch blocked")

    assert seal(cfg, 4, 5, cancelled=[B]) == "sealed"
    assert stored(cfg, 4) == (5, 5, "5")
    assert candidates(cfg, 4, "last", 3) == AE
    assert candidates(cfg, 4, "first", 3) == ((10, 1, 3, 3), (40, 1, 1, 1), (50, 1, 2, 2))
    assert record(cfg, 4, *B) == "replay"
    assert seal(cfg, 4, 5, cancelled=[B]) == "replay"
    assert seal(cfg, 4, 5, cancelled=[]) == "conflict"
    assert seal(cfg, 4, 5, cancelled=[(5, b"E5", 10)]) == "conflict"
    assert seal(cfg, 4, 5, cancelled=[(5, b"other", 20)]) == "conflict"
    assert candidates(cfg, 4, "last", 3) == AE
    with tx(cfg) as cur:
        wrong = sql(cur, """SELECT DISTINCT w.member_id
            FROM (SELECT round_id, draw_seq, member_id FROM draw_event
                  WHERE round_id=4 ORDER BY draw_seq DESC LIMIT 3) w
            LEFT JOIN draw_cancelled c USING (round_id, draw_seq)
            WHERE c.draw_seq IS NULL""")
        assert wrong == ((10,),)
    print("PASS last 3 after cancelling B: truncate-first=A, filter-first=E,A,A -> A/E; raw=5")

    for bad_n in (0, True, 2.5, 501):
        try:
            candidates(cfg, 4, "last", bad_n)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid window size accepted")
    assert seal(cfg, 5, 5, cancelled=[D]) == "sealed"
    assert candidates(cfg, 5, "first", 3) == AE
    assert candidates(cfg, 5, "last", 3) == AB
    assert seal(cfg, 6, 5, cancelled=[A1]) == "sealed"
    assert candidates(cfg, 6, "last", 3) == ((10, 1, 4, 4), (20, 1, 5, 5), (50, 1, 2, 2))
    assert seal(cfg, 7, 5, cancelled=EVENTS) == "sealed"
    assert candidates(cfg, 7, "last", 3) == ()
    assert stored(cfg, 7) == (5, 5, "1,2,3,4,5")
    print("PASS first 3 backfill=A/E, cancelling one A keeps the other, all cancelled=sealed empty")
    compete(cfg, 8, rollback=False)
    compete(cfg, 9, rollback=True)


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
