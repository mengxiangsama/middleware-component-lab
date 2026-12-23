"""Treat PostgreSQL NOTIFY as a hint, not a unit of business work."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

from verify_receipts import verify_receipts

HERE = Path(__file__).resolve().parent
DRAIN = (HERE / "drain.sql").read_text()


def verify(port, data, password):
    options = dict(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                   password=password, connect_timeout=3, autocommit=True,
                   options="-c statement_timeout=4000")
    with (psycopg.connect(**options) as writer, psycopg.connect(**options) as listener,
          psycopg.connect(**options) as worker):
        assert Path(writer.execute("SHOW data_directory").fetchone()[0]).resolve() == data
        version = writer.execute("SHOW server_version").fetchone()[0]
        assert version.split()[0] in {"17.8", "17.12"}, version
        writer.execute("""CREATE TABLE shipment_pending(
            id int PRIMARY KEY, parcels int NOT NULL, done_at timestamptz);
            CREATE INDEX pending_id ON shipment_pending(id) WHERE done_at IS NULL;
            CREATE TABLE shipment_local_receipt(id int PRIMARY KEY, parcels int NOT NULL);
        """)
        listener.execute("LISTEN shipment_ready_batch")

        def enqueue(id, parcels):
            writer.execute("INSERT INTO shipment_pending(id,parcels) VALUES (%s,%s)", (id, parcels))
            writer.execute("SELECT pg_notify('shipment_ready_batch','wake')")

        def notices():
            return [note.payload for note in listener.notifies(timeout=0.2)]

        def claim(limit):
            return sorted(row[0] for row in worker.execute(DRAIN, {"limit": limit}).fetchall())

        def drain():
            processed = []
            while batch := claim(2):
                processed.extend(batch)
            return processed

        def pending():
            return [r[0] for r in worker.execute(
                "SELECT id FROM shipment_pending WHERE done_at IS NULL ORDER BY id")]

        with writer.transaction():
            enqueue(101, 2)
            enqueue(102, 3)
            enqueue(103, 1)
            assert not notices() and not pending()
        assert notices() == ["wake"]
        assert claim(1) == [101]
        assert pending() == [102, 103] and not notices()
        print(f"PostgreSQL {version}; psycopg {psycopg.__version__}; one wake, two of three records left by naive handler")
        assert drain() == [102, 103] and pending() == []
        assert drain() == []

        with writer.transaction():
            enqueue(104, 4)
            enqueue(105, 5)
        assert notices() == ["wake"]
        with writer.transaction():
            writer.execute("SELECT id FROM shipment_pending WHERE id=104 FOR UPDATE")
            assert drain() == [105]
            assert pending() == [104]  # empty claim does not mean finished
        assert not notices()
        assert drain() == [104]  # periodic scan after row lock release
        assert drain() == [] and pending() == []
        assert worker.execute(
            "SELECT id,parcels FROM shipment_local_receipt ORDER BY id"
        ).fetchall() == [(101, 2), (102, 3), (103, 1), (104, 4), (105, 5)]
        print("scan drains all five exact receipts; a locked row is recovered without another notification")

        with psycopg.connect(**options) as other, psycopg.connect(**options) as observer:
            verify_receipts(writer, worker, other, observer, enqueue, notices, claim)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    source = HERE.parent / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("postgres_fixture", source)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.verify = verify
    fixture.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
