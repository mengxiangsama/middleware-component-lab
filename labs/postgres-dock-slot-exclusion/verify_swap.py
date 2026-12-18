"""Run on an isolated PostgreSQL fixture; observe atomic state from another session."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep

import psycopg
from psycopg.errors import ExclusionViolation

from swap import swap


def verify_swap(options, observer):
    observer.execute(Path(__file__).with_name("swap.sql").read_text(encoding="utf-8"))

    def put(key, dock, start, end):
        observer.execute("""
            INSERT INTO dock_swap_slot(id,dock,slot)
            VALUES (%s,%s,tstzrange(%s,%s,'[)'))
        """, (key, dock, f"2026-12-18 {start}:00+08", f"2026-12-18 {end}:00+08"))

    def state():
        return observer.execute("""
            SELECT id, extract(hour FROM lower(slot) AT TIME ZONE 'Asia/Shanghai')::int, revision
            FROM dock_swap_slot WHERE NOT cancelled ORDER BY id
        """).fetchall()

    def naive_first(conn):
        conn.execute("""
            UPDATE dock_swap_slot SET slot=(SELECT slot FROM dock_swap_slot WHERE id='B'),
                revision=revision+1 WHERE id='A'
        """)

    put("A", "east", 10, 11)
    put("B", "east", 11, 12)
    put("C", "east", 12, 13)
    put("D", "west", 10, 11)
    before = [("A", 10, 1), ("B", 11, 1), ("C", 12, 1), ("D", 10, 1)]
    after = [("A", 11, 2), ("B", 10, 2), ("C", 12, 1), ("D", 10, 1)]

    try:
        naive_first(observer)
    except ExclusionViolation as error:
        assert error.diag.constraint_name == "swap_no_overlap"
    else:
        raise AssertionError("ordinary update must not allow even temporary overlap")
    assert state() == before

    with psycopg.connect(**options) as writer:
        try:
            with writer.transaction():
                writer.execute("SET CONSTRAINTS swap_no_overlap DEFERRED")
                naive_first(writer)
                assert state() == before, "the other connection saw an uncommitted intermediate state"
                # Final change still overlaps C; letting COMMIT check must roll back both edits.
                writer.execute("""
                    UPDATE dock_swap_slot
                    SET slot=(SELECT slot FROM dock_swap_slot WHERE id='C'), revision=revision+1
                    WHERE id='B'
                """)
        except ExclusionViolation as error:
            assert error.sqlstate == "23P01" and error.diag.constraint_name == "swap_no_overlap"
        else:
            raise AssertionError("invalid final state committed")
    assert state() == before
    print("PASS immediate first update and conflicting final COMMIT rejected; A/B/C/D unchanged")

    with (psycopg.connect(**options) as gate, psycopg.connect(**options) as worker_a,
          psycopg.connect(**options) as worker_b, ThreadPoolExecutor(max_workers=2) as pool):
        worker_pids = [worker_a.info.backend_pid, worker_b.info.backend_pid]
        with gate.transaction():
            gate.execute("SELECT id FROM dock_swap_slot WHERE id='A' FOR UPDATE")
            fa = pool.submit(swap, worker_a, ("A", 1), ("B", 1))
            fb = pool.submit(swap, worker_b, ("B", 1), ("A", 1))
            deadline = monotonic() + 4
            while True:
                blockers = [observer.execute("SELECT pg_blocking_pids(%s)",
                            (pid,)).fetchone()[0] for pid in worker_pids]
                if all(blockers):
                    break
                if fa.done() or fb.done() or monotonic() >= deadline:
                    raise AssertionError(f"expected both workers to wait: {blockers}")
                sleep(0.02)
            assert state() == before
        assert sorted([fa.result(timeout=8), fb.result(timeout=8)]) == ["STALE", "SWAPPED"]
    assert state() == after
    assert swap(observer, ("A", 1), ("B", 1)) == "STALE"
    assert swap(observer, ("A", 2), ("D", 1)) == "DIFFERENT_DOCK"
    observer.execute("UPDATE dock_swap_slot SET cancelled=true WHERE id='C'")
    assert swap(observer, ("B", 2), ("C", 1)) == "STALE"
    assert state() == [row for row in after if row[0] != "C"]
    print("PASS reverse-order concurrent requested swaps: one SWAPPED, one STALE; A11/B10 rev2")
    print("PASS stale replay, cross-dock and cancelled input did not modify either booking")
