from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main as with_mysql
from verify_server import main as with_clickhouse


def strings(result):
    return [tuple(Decimal(x) for x in row.split('\t')) for row in result.splitlines()]


def scale(db, table):
    return db.query(f"""SELECT name, type FROM system.columns WHERE database='default'
        AND table='{table}' AND name != 'event_id' ORDER BY name""", "TSVRaw").splitlines()


def write(db, table, source, endpoint_precision, endpoint_scale, delta_scale):
    # Lossy control only. Real candidates use guard.load_once.
    for key, old, new, delta in source:
        # These identifiers/types are fixture-controlled; bind all source data as parameters.
        db.query(f"""INSERT INTO {table} SELECT {{id:UInt32}},
            CAST(toDecimal64({{old:String}}, {endpoint_scale}) AS Decimal({endpoint_precision}, {endpoint_scale})),
            CAST(toDecimal64({{new:String}}, {endpoint_scale}) AS Decimal({endpoint_precision}, {endpoint_scale})),
            toDecimal64({{delta:String}}, {delta_scale})""",
                 params={"id": key, "old": format(old, "f"), "new": format(new, "f"),
                         "delta": format(delta, "f")})


def ch_results(db, exact, mixed):
    for name, endpoints, delta in (
            ("old_scale", "Decimal(10,2)", "Decimal(10,2)"),
            ("mixed_copy", "Decimal(10,2)", "Decimal(10,4)"),
            ("shadow_price", "Decimal(12,4)", "Decimal(10,4)")):
        db.query(f"""CREATE TABLE {name} (event_id UInt32, old_price {endpoints}, new_price {endpoints},
                price_change {delta}) ENGINE=MergeTree ORDER BY event_id""")
    write(db, "old_scale", exact, 10, 2, 2)
    write(db, "mixed_copy", mixed, 10, 2, 4)
    write(db, "shadow_price", exact, 12, 4, 4)

    def values(table):
        return strings(db.query(f"""SELECT old_price, new_price, price_change,
                        new_price-old_price FROM {table} ORDER BY event_id""", "TSVRaw"))

    def decimals(*xs):
        return tuple(map(Decimal, xs))

    assert scale(db, "old_scale") == [
        "new_price\tDecimal(10, 2)", "old_price\tDecimal(10, 2)", "price_change\tDecimal(10, 2)"]
    lost = values("old_scale")
    assert lost[0] == decimals("12.34", "12.34", "0", "0"), lost
    assert lost[1] == decimals("99999999.99", "99999998.99", "-1", "-1"), lost
    db.query("""ALTER TABLE old_scale MODIFY COLUMN old_price Decimal(12,4),
        MODIFY COLUMN new_price Decimal(12,4), MODIFY COLUMN price_change Decimal(10,4)
        SETTINGS mutations_sync=2""")
    assert scale(db, "old_scale") == [
        "new_price\tDecimal(12, 4)", "old_price\tDecimal(12, 4)", "price_change\tDecimal(10, 4)"]
    assert values("old_scale") == lost, values("old_scale")

    copied = values("mixed_copy")
    assert copied[0] == decimals("12.34", "12.35", "0.0098", "0.0100"), copied
    shadow = values("shadow_price")
    assert shadow == [decimals("12.3401", "12.3499", "0.0098", "0.0098"),
                      decimals("99999999.9900", "99999998.9900", "-1", "-1")], shadow
    assert scale(db, "shadow_price") == scale(db, "old_scale")
    max_if_10_4 = Decimal("999999.9999")
    assert shadow[1][0] > max_if_10_4
    assert shadow[1][0] <= Decimal("99999999.9999")
    print("ClickHouse", db.query("SELECT version()", "TSVRaw").strip())
    print("old scale and widened old record:", lost[0], "(not recovered)")
    print("mixed source stored delta != recalculated delta:", copied[0])
    print("backfilled from exact source:", shadow, "(wide endpoints preserve eight integer digits)")


def mysql_rows(mysql_cfg, expected_version):
    with closing(pymysql.connect(**mysql_cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        version = cur.fetchone()[0]
        if expected_version.endswith("."):
            assert version.startswith(expected_version), version
        else:
            assert version == expected_version, version
        print("MySQL", version)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE card_price_lab")
        cur.execute("USE card_price_lab")
        for sql in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if sql.strip():
                cur.execute(sql)
        cur.executemany("INSERT INTO exact_price VALUES (%s,%s,%s,%s)", [
            (1, "12.3401", "12.3499", "0.0098"),
            (2, "99999999.9900", "99999998.9900", "-1.0000"),
        ])
        cur.execute("INSERT INTO mixed_price SELECT * FROM exact_price")
        cur.execute("SELECT * FROM exact_price ORDER BY event_id")
        exact = cur.fetchall()
        cur.execute("SELECT * FROM mixed_price ORDER BY event_id")
        mixed = cur.fetchall()
    assert mixed[0] == (1, Decimal("12.34"), Decimal("12.35"), Decimal("0.0098")), mixed
    return exact, mixed


def run(mysql_cfg, _data, ch22, work):
    exact, mixed = mysql_rows(mysql_cfg, "8.0.46")
    with_clickhouse(ch22, work, exercise=lambda db: ch_results(db, exact, mixed))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep verification enabled")
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, ch22, work = map(lambda s: Path(s).resolve(), sys.argv[1:])
    with_mysql(server, base, lib, exercise=lambda cfg, data: run(cfg, data, ch22, work))
