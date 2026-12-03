"""Verify version-based projection of ClickHouse shipment corrections."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import chdb
from chdb.session import Session


def text(session, sql):
    return str(session.query(sql, "TSV")).strip()


def expect(session, sql, expected):
    actual = text(session, sql)
    if actual != expected:
        raise AssertionError(f"Expected {expected!r}, got {actual!r}\n{sql}")


def verify(session):
    print(f"chDB {chdb.__version__}, ClickHouse {text(session, 'SELECT version()')}")
    session.query("""
        CREATE TABLE shipment_value (
            shop_id UInt16,
            shipment_no String,
            event_version UInt64,
            amount_cents UInt64
        ) ENGINE = ReplacingMergeTree(event_version)
        ORDER BY (shop_id, shipment_no)
    """)

    # Freeze background merges so the duplicate rows are observable in every run.
    session.query("SYSTEM STOP MERGES shipment_value")
    for row in ("101, 'S-11', 2, 1500", "101, 'S-11', 2, 1500",
                "101, 'S-11', 1, 1000", "202, 'S-11', 1, 800"):
        session.query(f"INSERT INTO shipment_value VALUES ({row})")

    expect(session, "SELECT count(), sum(amount_cents) FROM shipment_value", "4\t4800")
    expect(session, """
        SELECT shop_id, shipment_no, event_version, amount_cents
        FROM shipment_value FINAL ORDER BY shop_id, shipment_no
    """, "101\tS-11\t2\t1500\n202\tS-11\t1\t800")
    expect(session, "SELECT count(), sum(amount_cents) FROM shipment_value FINAL", "2\t2300")
    print("Before merges: raw 4 rows / 4800 cents, FINAL 2 rows / 2300 cents.")
    print("Shop 101 kept version 2 (1500 cents); shop 202 kept its own S-11 (800 cents).")

    session.query("SYSTEM START MERGES shipment_value")
    session.query("OPTIMIZE TABLE shipment_value FINAL")
    expect(session, "SELECT count(), sum(amount_cents) FROM shipment_value", "2\t2300")
    print("After the lab merge: raw table has 2 rows / 2300 cents.")


def verify_partition_boundary(session):
    session.query("""
        CREATE TABLE shipment_by_report_day (
            reported_day Date,
            shop_id UInt16,
            shipment_no String,
            event_version UInt64,
            amount_cents UInt64
        ) ENGINE = ReplacingMergeTree(event_version)
        PARTITION BY reported_day
        ORDER BY (shop_id, shipment_no)
    """)
    session.query("""
        INSERT INTO shipment_by_report_day VALUES
            ('2026-12-01', 101, 'S-11', 1, 1000),
            ('2026-12-02', 101, 'S-11', 2, 1500)
    """)
    session.query("OPTIMIZE TABLE shipment_by_report_day FINAL")
    expect(session, "SELECT count(), sum(amount_cents) FROM shipment_by_report_day", "2\t2500")
    final_query = "SELECT count(), sum(amount_cents) FROM shipment_by_report_day FINAL"
    expect(session, final_query + " SETTINGS do_not_merge_across_partitions_select_final = 0", "1\t1500")
    expect(session, final_query + " SETTINGS do_not_merge_across_partitions_select_final = 1", "2\t2500")
    print("Across reporting partitions: FINAL = 1 row / 1500 cents; partition-local FINAL = 2 rows / 2500 cents.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="mcl-clickhouse-shipments-") as scratch:
        with closing(Session(str(Path(scratch) / "session"))) as session:
            verify(session)
            verify_partition_boundary(session)
