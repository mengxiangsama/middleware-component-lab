from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import psycopg

from verify_bays import verify_bays
from verify_bay_maintenance import verify_bay_maintenance
from verify_maintenance import verify_maintenance
from verify_commands import verify_commands
from verify_swap import verify_swap
from verify_swap_receipt import verify_swap_receipt
from verify_transfer import verify_transfer
from verify_preferred import verify_preferred
from verify_shared import verify_shared
from verify_waitlist import verify_waitlist
from verify_capacity_change import verify_capacity_change

SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def verify_fixed_hours(conn, rejects):
    # Negative control: the same unique key allows overlapping, variable windows.
    conn.execute("""
        CREATE TEMP TABLE start_only (
            dock text, starts_at timestamptz, ends_at timestamptz, UNIQUE (dock, starts_at)
        )
    """)
    conn.execute("""
        INSERT INTO start_only VALUES
          ('east', '2026-12-17 10:00+00', '2026-12-17 11:00+00'),
          ('east', '2026-12-17 10:45+00', '2026-12-17 11:15+00')
    """)
    assert conn.execute("""
        SELECT count(*) FROM start_only a JOIN start_only b USING (dock)
        WHERE a.starts_at < b.starts_at AND a.ends_at > b.starts_at
    """).fetchone() == (1,)
    print("PASS unique start alone allowed one overlapping pair")

    assert not conn.execute("SELECT 1 FROM pg_extension WHERE extname='btree_gist'").fetchone()
    conn.execute(Path(__file__).with_name("fixed_hour.sql").read_text(encoding="utf-8"))

    def book(key, time):
        conn.execute("INSERT INTO dock_hour (id,dock,starts_at) VALUES (%s,'east',%s)",
                     (key, f"2026-12-17 {time}"))

    book("one", "10:00+00")
    book("next", "11:00+00")
    rejects("23514", "whole_hour", lambda: book("partial", "10:45+00"))
    rejects("23505", "one_active_hour", lambda: book("duplicate", "18:00+08"))
    assert conn.execute("UPDATE dock_hour SET cancelled=true WHERE id='one' AND NOT cancelled").rowcount == 1
    book("reuse", "18:00+08")
    assert conn.execute("SELECT id FROM dock_hour WHERE NOT cancelled ORDER BY starts_at").fetchall() == [
        ("reuse",), ("next",)
    ]
    print("PASS fixed hours without btree_gist: misaligned=23514 duplicate=23505 active=reuse,next")


def verify(port, data, password):
    options = dict(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                   password=password, connect_timeout=3, autocommit=True,
                   options="-c statement_timeout=7000 -c timezone=UTC")
    with psycopg.connect(**options) as conn:
        assert conn.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        assert Path(conn.execute("SHOW data_directory").fetchone()[0]).resolve() == data
        version = conn.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("17.8"), version
        def add(id, dock, start, end, bounds="[)"):
            conn.execute("INSERT INTO dock_slot (id,dock,slot) VALUES (%s,%s,tstzrange(%s,%s,%s))",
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

        verify_fixed_hours(conn, rejects)
        conn.execute(SCHEMA)
        version_ext = conn.execute("SELECT extversion FROM pg_extension WHERE extname='btree_gist'").fetchone()[0]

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
        print("adjacent same dock and overlapping time at other dock accepted; initial checks=3 rows")
        verify_commands(options, conn)
        verify_shared(options, conn)
        verify_capacity_change(options, conn)
        verify_bays(options, conn)
        verify_swap(options, conn)
        verify_swap_receipt(options, conn)
        verify_maintenance(options, conn)
        verify_bay_maintenance(options, conn)
        verify_transfer(options, conn)
        verify_preferred(options, conn)
        verify_waitlist(options, conn)
        if sys.argv[3:] in (["--local-time"], ["--rule-change"]):
            from verify_local import verify_local

            verify_local(options, conn)
        if sys.argv[3:] == ["--rule-change"]:
            from verify_rule_change import verify_rule_change

            verify_rule_change(options, conn, Path(sys.argv[2]))


if __name__ == "__main__":
    source = Path(__file__).resolve().parent.parent / "postgres-shipment-check-not-valid" / "verify.py"
    spec = spec_from_file_location("postgres_fixture", source)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.verify = verify
    fixture.boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
