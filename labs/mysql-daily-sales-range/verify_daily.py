"""MySQL fixture for Shanghai sales-day correctness and index access."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
import re
import signal
import sys
from zoneinfo import ZoneInfo

import pymysql

from verify import interrupt, main


HERE = Path(__file__).parent
CN = ZoneInfo("Asia/Shanghai")
START = date(2026, 11, 30)
END = date(2026, 12, 3)
LOCAL_DAY = ("DATE(CONVERT_TZ(TIMESTAMPADD(SECOND, paid_epoch_s, '1970-01-01 00:00:00'), "
             "'+00:00', '+08:00'))")
MODULO_DAY = "DATE(FROM_UNIXTIME(paid_epoch_s - MOD(paid_epoch_s, 86400)))"
SELECT_SUM = "SELECT SUM(amount_cent) FROM payment_fact WHERE status='PAID' AND "
RAW = SELECT_SUM + "paid_epoch_s >= %s AND paid_epoch_s < %s"
WRAPPED = SELECT_SUM + LOCAL_DAY + " >= %s AND " + LOCAL_DAY + " < %s"


def epoch(day):
    return int(datetime.combine(day, time.min, CN).timestamp())


def node_for_payment(node):
    if isinstance(node, dict):
        if node.get("table_name") == "payment_fact":
            return node
        for value in node.values():
            if (found := node_for_payment(value)) is not None:
                return found
    if isinstance(node, list):
        for value in node:
            if (found := node_for_payment(value)) is not None:
                return found
    return None


def inspect(c, sql, args):
    c.execute("EXPLAIN FORMAT=JSON " + sql, args)
    table = node_for_payment(json.loads(c.fetchone()[0]))
    assert table is not None
    c.execute("EXPLAIN ANALYZE " + sql, args)
    tree = c.fetchone()[0]
    # This isolated, simple query has no nested loops; print MySQL's observed rows.
    rows = [int(n) for n in re.findall(r"actual time=[^)]*? rows=(\d+) loops=1", tree)]
    assert rows, tree
    return table, max(rows), tree


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("SELECT VERSION()")
        print("MySQL", c.fetchone()[0], flush=True)
        c.execute("CREATE DATABASE lab_daily_sales")
        c.execute("USE lab_daily_sales")
        for sql in (HERE / "schema.sql").read_text().split(";"):
            if sql.strip():
                c.execute(sql)
        c.executemany("INSERT INTO date_dim VALUES (%s)",
                      [(START + timedelta(days=n),) for n in range(4)])
        start, end, dec1 = epoch(START), epoch(END), epoch(START + timedelta(days=1))
        amount = "INSERT INTO payment_fact VALUES (%s,%s,%s,%s)"
        filler = 36000
        c.executemany(amount, [
            (i + 10, "PAID" if i % 2 else "PENDING",
             start - 40 * 86400 + i * 23 if i % 2 else dec1 + i, 919)
            for i in range(filler)
        ])
        c.executemany(amount, [
            (1, "PAID", dec1 - 1, 700),           # Nov 30, 23:59:59 Shanghai
            (2, "PAID", dec1, 1100),              # Dec 1, 00:00:00
            (3, "PAID", dec1 + 8 * 3600, 1300),   # Dec 1, 08:00:00
            (4, "PAID", start - 1, 5000),
            (5, "PAID", end, 7000),               # Exactly the exclusive end.
            (6, "PENDING", start + 1, 9000),
        ])
        c.execute("ANALYZE TABLE payment_fact")
        c.fetchall()
        c.execute("SET SESSION time_zone='+08:00'")
        c.execute(f"SELECT {MODULO_DAY} AS d,SUM(amount_cent) FROM payment_fact "
                  "WHERE status='PAID' AND paid_epoch_s >= %s AND paid_epoch_s < %s "
                  "GROUP BY d ORDER BY d", (start, end))
        assert [(x.isoformat(), int(v)) for x, v in c.fetchall()] == [
            ("2026-11-30", 1800), ("2026-12-01", 1300)]
        print("UTC-modulo with MySQL session already +08:00: Nov 30=1800, Dec 1=1300")
        query = (HERE / "daily.sql").read_text()
        for zone in ("+08:00", "+00:00", "-05:00"):
            c.execute("SET SESSION time_zone=%s", (zone,))
            c.execute(query, (start, end, START, END))
            assert [(d.isoformat(), n, int(v)) for d, n, v in c.fetchall()] == [
                ("2026-11-30", 1, 700), ("2026-12-01", 2, 2400), ("2026-12-02", 0, 0)]
        print("Shanghai range: Nov 30=700, Dec 1=2400, Dec 2=0 in all three sessions")

        c.execute(RAW, (start, end))
        assert c.fetchone()[0] == 3100
        c.execute(WRAPPED, (START, END))
        assert c.fetchone()[0] == 3100
        good, _, _ = inspect(c, RAW, (start, end))
        bad, _, default_wrapped = inspect(c, WRAPPED, (START, END))
        assert good["access_type"] == "range" and good["key"] == "ix_status_paid_at", good
        assert good["used_key_parts"] == ["status", "paid_epoch_s"], good
        assert "paid_epoch_s" not in bad.get("used_key_parts", []), bad
        print("default wrapped used parts:", bad.get("used_key_parts"))
        print("default wrapped plan (rows may be post-index-filter):\n" + default_wrapped)
        # With ICP on, EXPLAIN ANALYZE's iterator may expose only the three rows
        # emitted after filtering inside InnoDB, not how many entries it tested.
        # Disable ICP for both comparisons to expose the input to the SQL filter.
        c.execute("SET SESSION optimizer_switch='index_condition_pushdown=off'")
        _, small, good_tree = inspect(c, RAW, (start, end))
        _, large, bad_tree = inspect(c, WRAPPED, (START, END))
        assert small == 3 and large >= filler // 2, (good_tree, bad_tree)
        print(f"same SUM, ICP disabled: raw index range emitted {small} rows; "
              f"wrapped-date source emitted {large} rows before SQL filter")
        print("raw plan:\n" + good_tree)
        print("wrapped plan:\n" + bad_tree)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
