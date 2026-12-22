"""Two real writers and a separate observer for a local shipment receipt."""
from concurrent.futures import ThreadPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import signal
import sys
from time import monotonic, sleep

import psycopg

ADD = """INSERT INTO shipment_request(shop,request_ref,parcel_count)
         VALUES (%s,%s,%s) ON CONFLICT (shop,request_ref) DO NOTHING
         RETURNING id, parcel_count"""
READ = """SELECT id, parcel_count FROM shipment_request
          WHERE shop=%s AND request_ref=%s"""
NAIVE = "WITH inserted AS (" + ADD + ") SELECT * FROM inserted UNION ALL " + READ + """
         AND NOT EXISTS (SELECT 1 FROM inserted)"""


def record(conn, shop, ref, parcels):
    with conn.transaction():
        row = conn.execute(ADD, (shop, ref, parcels)).fetchone()
        if row:
            label = "CREATED"
        else:
            # A separate statement obtains a new READ COMMITTED snapshot.
            row = conn.execute(READ, (shop, ref)).fetchone()
            if row is None:
                raise RuntimeError("receipt missing; stop and reconcile")
            if row[1] != parcels:
                raise ValueError("same request, different parcel count")
            label = "REPLAY"
    return label, row[0]


def blocked(observer, waiter, owner):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        blockers = observer.execute("SELECT pg_blocking_pids(%s)",
                                    (waiter.info.backend_pid,)).fetchone()[0]
        if owner.info.backend_pid in blockers:
            return
        sleep(.02)
    raise AssertionError("second inserter did not wait for the first")


def verify(port, data, password):
    opts = dict(host="127.0.0.1", port=port, user="lab", dbname="postgres", password=password,
                connect_timeout=3, options="-c statement_timeout=6000")
    with (psycopg.connect(**opts, autocommit=True) as observer,
          psycopg.connect(**opts) as owner,
          psycopg.connect(**opts, autocommit=True) as rival,
          ThreadPoolExecutor(max_workers=1) as workers):
        assert observer.info.server_version == 170008
        assert Path(observer.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        assert observer.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        observer.execute("""CREATE TABLE shipment_request(
                         id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                         shop int NOT NULL, request_ref text NOT NULL, parcel_count int NOT NULL
                         CHECK (parcel_count > 0), UNIQUE(shop,request_ref))""")

        first = owner.execute(ADD, (7, "R1", 3)).fetchone()
        assert observer.execute(READ, (7, "R1")).fetchone() is None
        def same_statement():
            with rival.transaction():
                old = rival.execute(NAIVE, (7, "R1", 3, 7, "R1")).fetchall()
                current = rival.execute(READ, (7, "R1")).fetchone()
                return old, current
        pending = workers.submit(same_statement)
        blocked(observer, rival, owner)
        owner.commit()
        assert pending.result(timeout=7) == ([], first)
        assert record(rival, 7, "R1", 3) == ("REPLAY", first[0])
        try:
            record(rival, 7, "R1", 4)
        except ValueError:
            pass
        else:
            raise AssertionError("changed packet count should conflict")
        assert observer.execute(READ, (7, "R1")).fetchone() == first

        # Run the corrected route during a real race, not only after a known commit.
        second = owner.execute(ADD, (7, "R2", 5)).fetchone()
        pending = workers.submit(record, rival, 7, "R2", 5)
        blocked(observer, rival, owner)
        owner.commit()
        assert pending.result(timeout=7) == ("REPLAY", second[0])

        provisional = owner.execute(ADD, (7, "R3", 2)).fetchone()
        pending = workers.submit(record, rival, 7, "R3", 2)
        blocked(observer, rival, owner)
        owner.rollback()
        action, actual = pending.result(timeout=7)
        assert action == "CREATED" and actual != provisional[0]
        assert observer.execute(READ, (7, "R3")).fetchone() == (actual, 2)
        assert observer.execute("SELECT count(*) FROM shipment_request").fetchone() == (3,)
        print(f"PostgreSQL 17.8: first transaction committed; same-statement receipt empty; next SELECT returned {first}")
        print(f"Concurrent replay returned existing {second}; changed payload rejected; aborted owner yielded new ID {actual}")


def interrupt(_sig, _frame):
    raise SystemExit(143)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run with assertions enabled")
    signal.signal(signal.SIGTERM, interrupt)
    helper = Path(__file__).resolve().parents[1] / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("local_pg_bootstrap", helper)
    bootstrap = module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.verify = verify
    bootstrap.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
