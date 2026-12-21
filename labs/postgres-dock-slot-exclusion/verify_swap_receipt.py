"""Exercise the same-request race and receipt failure with actual PostgreSQL sessions."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
from psycopg.errors import RaiseException

from swap import swap_with_receipt


def verify_swap_receipt(options, obs):
    for key, start, end in (("R1", "10:00", "11:00"), ("R2", "11:00", "12:00")):
        obs.execute("""INSERT INTO dock_swap_slot (id,dock,slot)
                       VALUES (%s,'receipt-bay',tstzrange(%s,%s,'[)'))""",
                    (key, f"2026-12-18 {start}+08", f"2026-12-18 {end}+08"))

    def live():
        return obs.execute("""
            SELECT id,extract(hour FROM lower(slot) AT TIME ZONE 'Asia/Shanghai')::int,revision
            FROM dock_swap_slot WHERE dock='receipt-bay' ORDER BY id
        """).fetchall()

    a, b = ("R1", 1), ("R2", 1)
    original = [("R1", 10, 1), ("R2", 11, 1)]
    with (psycopg.connect(**options) as blocker, psycopg.connect(**options) as first,
          psycopg.connect(**options) as second, ThreadPoolExecutor(max_workers=2) as pool):
        with blocker.transaction():
            blocker.execute("SELECT id FROM dock_swap_slot WHERE id='R1' FOR UPDATE")
            one = pool.submit(swap_with_receipt, first, "request-1", a, b)

            def await_block(pid, blocker_pid):
                deadline = monotonic() + 4
                while monotonic() < deadline:
                    if blocker_pid in obs.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]:
                        return
                    sleep(0.02)
                raise AssertionError("expected PostgreSQL lock wait")

            await_block(first.info.backend_pid, blocker.info.backend_pid)
            duplicate = pool.submit(swap_with_receipt, second, "request-1", b, a)
            await_block(second.info.backend_pid, first.info.backend_pid)
            assert live() == original
            assert obs.execute("SELECT count(*) FROM dock_swap_request").fetchone() == (0,)
        receipt = one.result(timeout=8)
        assert receipt == duplicate.result(timeout=8)
    assert receipt == {"outcome": "SWAPPED", "bookings": [
        {"id":"R1","dock":"receipt-bay","start_utc":"2026-12-18T03:00:00+00:00",
         "end_utc":"2026-12-18T04:00:00+00:00","revision":2},
        {"id":"R2","dock":"receipt-bay","start_utc":"2026-12-18T02:00:00+00:00",
         "end_utc":"2026-12-18T03:00:00+00:00","revision":2},
    ]}
    assert live() == [("R1", 11, 2), ("R2", 10, 2)]
    assert swap_with_receipt(obs, "request-1", a, ("R2", 2)) == {"outcome": "KEY_CONFLICT"}
    assert swap_with_receipt(obs, "different-key", a, b) == {"outcome": "STALE"}

    # Fail the final receipt write after both window updates. A trigger with
    # ordinary RAISE EXCEPTION is an unexpected infrastructure error, not OCCUPIED.
    obs.execute("""
      CREATE FUNCTION reject_swap_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN IF NEW.request_id='request-2' THEN RAISE EXCEPTION 'receipt write failed'; END IF;
      RETURN NEW; END $$;
      CREATE TRIGGER reject_swap_receipt BEFORE UPDATE ON dock_swap_request
      FOR EACH ROW EXECUTE FUNCTION reject_swap_receipt()
    """)
    revised = (("R1",2),("R2",2))
    try:
        swap_with_receipt(obs, "request-2", *revised)
    except RaiseException as e:
        assert str(e).startswith("receipt write failed")
    else:
        raise AssertionError("injected receipt failure must abort the swap")
    assert live() == [("R1", 11, 2), ("R2", 10, 2)]
    assert obs.execute("SELECT request_id FROM dock_swap_request WHERE request_id='request-2'").fetchone() is None
    obs.execute("DROP TRIGGER reject_swap_receipt ON dock_swap_request")
    assert swap_with_receipt(obs, "request-2", *revised)["outcome"] == "SWAPPED"
    assert live() == [("R1", 10, 3), ("R2", 11, 3)]
    with psycopg.connect(**options) as reopened:
        assert swap_with_receipt(reopened, "request-1", *reversed((a,b))) == receipt
    assert live() == [("R1", 10, 3), ("R2", 11, 3)]
    assert obs.execute("SELECT count(*) FROM dock_swap_request").fetchone() == (3,)
    print("PASS swap receipt: competing retry sees original revisions 2/2; live revisions 3/3 unchanged")
    print("PASS same key changed payload conflicts; stale key and receipt write failure leave bookings unchanged")
