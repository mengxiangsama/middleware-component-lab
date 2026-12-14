from contextlib import ExitStack
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

# Fixed timestamps below exercise exact boundaries, including in the Redis lab.
SCHEMA = """
CREATE TABLE job (
  id text PRIMARY KEY,
  priority integer NOT NULL,
  status text NOT NULL DEFAULT 'READY' CHECK (status IN ('READY','RUNNING','DONE')),
  epoch bigint NOT NULL DEFAULT 0,
  lease_until timestamptz
)"""
CLAIM = """
WITH candidate AS (
  SELECT id FROM job
  WHERE status='READY' OR (status='RUNNING' AND lease_until <= %(asof)s::timestamptz)
  ORDER BY priority DESC, id
  LIMIT 1 FOR UPDATE SKIP LOCKED
)
UPDATE job j SET status='RUNNING', epoch=j.epoch+1,
                 lease_until=%(asof)s::timestamptz + INTERVAL '1 minute'
FROM candidate c WHERE j.id=c.id
RETURNING j.id,j.epoch
"""
COMPLETE = """
UPDATE job SET status='DONE', lease_until=NULL
WHERE id=%s AND epoch=%s AND status='RUNNING' AND lease_until > %s::timestamptz
RETURNING id,epoch
"""


def at(hms):
    return f"2026-12-08 {hms}+00"


def verify(port, data, password):
    opts = dict(host="127.0.0.1", port=port, user="lab", dbname="postgres", password=password,
                connect_timeout=3, options="-c statement_timeout=2500")
    with ExitStack() as stack:
        observer = stack.enter_context(psycopg.connect(**opts, autocommit=True))
        assert Path(observer.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        postmaster = int((data / "postmaster.pid").read_text().splitlines()[0])
        print(f"local server pid={postmaster} port={port}")
        version = observer.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        a, b, c = [stack.enter_context(psycopg.connect(**opts)) for _ in range(3)]
        observer.execute(SCHEMA)
        observer.execute("INSERT INTO job(id,priority) VALUES ('000021',10),('000022',10)")
        states = "SELECT id,status,epoch FROM job ORDER BY id"
        assert observer.execute(states).fetchall() == [("000021","READY",0),("000022","READY",0)]

        def claim(conn, stamp):
            return conn.execute(CLAIM, {"asof": at(stamp)}).fetchone()

        def done(conn, job, stamp):
            return conn.execute(COMPLETE, (*job, at(stamp))).fetchone()

        old_attempt = claim(a, "08:00:00")
        assert old_attempt == ("000021", 1)
        second = claim(b, "08:00:00")
        assert second == ("000022", 1)
        b.commit()
        assert observer.execute(states).fetchall() == [("000021","READY",0),("000022","RUNNING",1)]
        a.rollback()
        old_attempt = claim(c, "08:00:30")
        assert old_attempt == ("000021", 1)
        c.commit()
        assert done(b, second, "08:00:31") == second
        b.commit()
        assert claim(a, "08:01:29") is None
        a.commit()
        assert done(c, old_attempt, "08:01:30") is None  # exact expiration boundary
        c.commit()
        newest = claim(a, "08:01:30")
        assert newest == ("000021", 2)
        a.commit()
        # Same job, stale epoch; even a timestamp inside the new lease cannot complete it.
        assert done(c, old_attempt, "08:01:31") is None
        c.commit()
        assert done(a, newest, "08:01:31") == newest
        a.commit()
        assert done(a, newest, "08:01:32") is None
        a.commit()
        assert observer.execute(states).fetchall() == [("000021","DONE",2),("000022","DONE",1)]
        print(f"PostgreSQL {version}; psycopg {psycopg.__version__}")
        print("locked 000021 skipped; 000022 committed; rollback made 000021 claimable")
        print("same-second expiry allowed new epoch=2; stale and duplicate completion matched 0")
        print("final: 000021=DONE/2; 000022=DONE/1")

        from lock_wait import verify_waits
        verify_waits(observer, a, b, c, COMPLETE)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep database checks enabled")
    helper = Path(__file__).resolve().parents[1] / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("local_pg_bootstrap", helper)
    bootstrap = module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.verify = verify
    bootstrap.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
