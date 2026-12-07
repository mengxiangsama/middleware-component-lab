from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

CALC = """
  SELECT id,
         extract(epoch FROM (date_add(paid, interval '1 day', 'America/New_York') - paid))::integer,
         extract(epoch FROM ((paid + interval '24 hours') - paid))::integer,
         checked_at >= date_add(paid, interval '1 day', 'America/New_York'),
         checked_at >= paid + interval '24 hours',
         date_add(paid, interval '1 day', 'America/New_York') = paid + interval '1 day'
  FROM order_sla ORDER BY id
"""


def verify(port, data, password):
    with psycopg.connect(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                         password=password, connect_timeout=3, autocommit=True) as conn:
        assert Path(conn.execute("SHOW data_directory").fetchone()[0]).resolve() == data
        version = conn.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        conn.execute("CREATE TABLE order_sla(id text PRIMARY KEY, paid timestamptz, checked_at timestamptz)")
        conn.execute("""
          INSERT INTO order_sla VALUES
          ('spring', timestamptz '2026-03-07 12:00:00-05', timestamptz '2026-03-08 12:30:00-04'),
          ('fall', timestamptz '2026-10-31 12:00:00-04', timestamptz '2026-11-01 11:30:00-05'),
          ('normal', timestamptz '2026-02-01 12:00:00-05', timestamptz '2026-02-02 12:00:00-05')
        """)
        expected = [
            ('fall', 90000, 86400, False, True),
            ('normal', 86400, 86400, True, True),
            ('spring', 82800, 86400, True, False),
        ]
        conn.execute("SET TIME ZONE 'America/New_York'")
        new_york = conn.execute(CALC).fetchall()
        assert new_york == [(*row, True) for row in expected], new_york
        conn.execute("SET TIME ZONE 'UTC'")
        utc = conn.execute(CALC).fetchall()
        assert utc == [(*row, row[0] == "normal") for row in expected], utc
        print(f"PostgreSQL={version} psycopg={psycopg.__version__}")
        print("ID calendar_seconds elapsed_seconds calendar_due elapsed_due; good under both session zones:")
        for row in expected:
            print(*row)
        print("Implicit calendar day changed on DST orders when session TimeZone changed; explicit zone did not.")


if __name__ == "__main__":
    # Reuse the existing, isolated loopback fixture, not that lab's business assertions.
    source = Path(__file__).resolve().parent.parent / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("postgres_fixture", source)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.verify = verify
    fixture.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
