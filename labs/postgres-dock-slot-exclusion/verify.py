from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

SCHEMA = """
CREATE TABLE dock_slot (
  id text PRIMARY KEY,
  dock text NOT NULL,
  slot tstzrange NOT NULL,
  CONSTRAINT half_open_finite CHECK (
    NOT isempty(slot) AND NOT lower_inf(slot) AND NOT upper_inf(slot)
    AND isfinite(lower(slot)) AND isfinite(upper(slot))
    AND lower_inc(slot) AND NOT upper_inc(slot)
  ),
  CONSTRAINT no_overlap EXCLUDE USING gist (dock WITH =, slot WITH &&)
)
"""


def verify(port, data, password):
    with psycopg.connect(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                         password=password, connect_timeout=3, autocommit=True) as conn:
        assert Path(conn.execute("SHOW data_directory").fetchone()[0]).resolve() == data
        version = conn.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        conn.execute("CREATE EXTENSION btree_gist")
        conn.execute("SET TIME ZONE 'UTC'")
        conn.execute(SCHEMA)
        version_ext = conn.execute("SELECT extversion FROM pg_extension WHERE extname='btree_gist'").fetchone()[0]

        def add(id, dock, start, end, bounds="[)"):
            conn.execute("INSERT INTO dock_slot VALUES (%s,%s,tstzrange(%s,%s,%s))",
                         (id, dock, start, end, bounds))

        def t(time):
            return f"2026-12-08 {time}+00"

        def rejects(state, label, call):
            try:
                with conn.transaction():
                    call()
            except psycopg.Error as error:
                assert error.sqlstate == state, (error.sqlstate, label)
                assert error.diag.constraint_name == label, error
            else:
                raise AssertionError(f"accepted row with violation {label}")

        add("old", "east-1", t("10:00"), t("11:00"))
        assert conn.execute("SELECT count(*) FROM dock_slot").fetchone() == (1,)
        rejects("23P01", "no_overlap", lambda: add("overlap", "east-1", t("10:45"), t("11:15")))
        add("ends-touch", "east-1", t("11:00"), t("12:00"))
        add("other-dock", "west-1", t("10:45"), t("11:15"))
        rejects("23514", "half_open_finite", lambda: add("empty", "east-1", t("13:00"), t("13:00")))
        rejects("23514", "half_open_finite", lambda: add("closed", "east-1", t("13:00"), t("14:00"), "[]"))
        rejects("23514", "half_open_finite", lambda: add("open-ended", "east-1", t("13:00"), None))
        rejects("23514", "half_open_finite", lambda: add("infinite-end", "east-1", t("13:00"), "infinity"))
        assert conn.execute("""
          SELECT upper_inf(slot), isfinite(upper(slot))
          FROM (SELECT tstzrange('2026-12-08 13:00+00', 'infinity', '[)') AS slot) s
        """).fetchone() == (False, False)
        assert conn.execute("SELECT id,dock FROM dock_slot ORDER BY id").fetchall() == [
            ("ends-touch", "east-1"), ("old", "east-1"), ("other-dock", "west-1")
        ]
        print(f"PostgreSQL={version} psycopg={psycopg.__version__} btree_gist={version_ext}")
        print("old=1; same dock overlap=23P01; four invalid range shapes=23514; explicit infinity distinct from missing bound")
        print("adjacent same dock and overlapping time at other dock accepted; final=3 rows")


if __name__ == "__main__":
    source = Path(__file__).resolve().parent.parent / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("postgres_fixture", source)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.verify = verify
    fixture.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
