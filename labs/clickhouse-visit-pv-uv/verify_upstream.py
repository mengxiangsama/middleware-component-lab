"""Use MySQL source seals, not a manifest inferred from ClickHouse arrivals."""
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import signal
import sys

import pymysql

from verify_coverage import DAYS, Receipt, expected, publish_covered, reject
from verify_publication import current, init_release, source
from verify_revision import create_history
from verify_server import main as clickhouse_main

DIRECTORY = Path(__file__).resolve().parent
SPEC = spec_from_file_location("isolated_mysql", DIRECTORY.parent / "mysql-commission-settlement/verify.py")
mysql = module_from_spec(SPEC)
SPEC.loader.exec_module(mysql)
sql = mysql.execute
FIELDS = "event_id,revision,visited_at,page,member_id,valid"
NAMES = FIELDS.split(",")


def record(conn, row):
    sql(conn, "INSERT INTO source_event VALUES (%s,%s,%s,%s,%s,%s)", row)


def seal_in_transaction(conn, batch):
    # Single ordered source writer for this lab. Caller adds corrections and
    # commits once; no destination read participates in creation of this seal.
    sql(conn, f"INSERT INTO sealed_event SELECT %s,{FIELDS} FROM source_event", (batch,))
    sql(conn, "INSERT INTO sealed_day SELECT %s,day_on FROM source_day", (batch,))
    sql(conn, """INSERT INTO sealed_header
        SELECT %s,COUNT(*) FROM sealed_event WHERE batch=%s""", (batch, batch))


def export_seal(conn, batch):
    header = sql(conn, "SELECT versions FROM sealed_header WHERE batch=%s", (batch,))
    if not header:
        return None
    days = sql(conn, "SELECT day_on FROM sealed_day WHERE batch=%s ORDER BY day_on", (batch,))
    events = sql(conn, f"SELECT {FIELDS} FROM sealed_event WHERE batch=%s ORDER BY event_id,revision", (batch,))
    return Receipt(batch, tuple(day.isoformat() for (day,) in days), header[0][0]), events


def stage(db, batch, manifest, received):
    for table, payload in ((expected(batch), manifest), (source(batch), received)):
        db.query(f"CREATE TABLE {table} AS visit_revision")
        if not payload:
            continue
        records = []
        for row in payload:
            event_id, revision, time, page, member, valid = row
            if not isinstance(time, str):
                time = time.isoformat(sep=" ", timespec="milliseconds")
            records.append(json.dumps(dict(zip(NAMES, (event_id, revision, time, page, member, valid)))))
        db.query(f"INSERT INTO {table} FORMAT JSONEachRow\n" + "\n".join(records))


def exercise(db, cfg):
    create_history(db)
    init_release(db)
    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as reader:
        assert sql(reader, "SELECT VERSION(),@@bind_address") == (("8.0.46", "127.0.0.1"),)
        assert sql(reader, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(writer, "CREATE DATABASE visit_authority")
        writer.select_db("visit_authority")
        reader.select_db("visit_authority")
        for statement in (DIRECTORY / "upstream-seal.sql").read_text().split(";"):
            if statement.strip():
                sql(writer, statement)
        base = [(11,1,"2026-12-08 04:00:00.000","home",7,1),
                (12,1,"2026-12-08 05:00:00.000","home",None,1),
                (13,1,"2026-12-09 04:00:00.000","home",8,1)]
        withdrawal = (13,2,"2026-12-09 04:00:00.000","home",8,0)
        other = (14,1,"2026-12-09 05:00:00.000","orders",7,1)
        with mysql.tx(writer):
            for row in base:
                record(writer, row)
            for day in DAYS:
                sql(writer, "INSERT INTO source_day VALUES (%s)", (day,))
            seal_in_transaction(writer, 1)
            assert export_seal(reader, 1) is None
        receipt, manifest = export_seal(reader, 1)
        stage(db, 1, manifest, base)
        assert publish_covered(db, 1, receipt) == ("published", [])
        prior = current(db)
        assert prior[-1] == (1, "PERIOD", None, 3, 1, 2)

        with mysql.tx(writer):
            record(writer, withdrawal)
            seal_in_transaction(writer, 2)
            assert export_seal(reader, 2) is None
            assert current(db) == prior

        # The delivery stream is separate. Its consumer got a later orders
        # row instead of the sealed withdrawal, so row count still matches.
        record(writer, other)
        receipt, manifest = export_seal(reader, 2)
        assert receipt.versions == len(manifest) == len(base + [other]) == 4
        stage(db, 2, manifest, base + [other])
        reject(db, 2, receipt, "difference", 1, 1)
        assert current(db) == prior
        print("uncommitted source seal hidden; equal counts 4/4 (missing withdrawal, extra orders) retain PV/UV 3/2")

        with mysql.tx(writer):
            seal_in_transaction(writer, 3)
        receipt, manifest = export_seal(reader, 3)
        stage(db, 3, manifest, base + [withdrawal, other, base[1]])
        assert publish_covered(db, 3, receipt) == ("published", [])
        assert current(db) == [(3, "DAY", DAYS[0], 2, 1, 1), (3, "DAY", DAYS[1], 0, 0, 0),
                               (3, "PERIOD", None, 2, 1, 1)]
        assert publish_covered(db, 3, receipt) == ("already active", [])
        assert publish_covered(db, 2, Receipt(2, DAYS, 4)) == ("stale", [])
        print("independent committed seal + replay accepted; home day 2 zero, period PV/UV 2/1; stale batch blocked")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, mysql.interrupt)
    mysqld, base, aio, ch, work = (Path(arg).resolve() for arg in sys.argv[1:])
    mysql.main(mysqld, base, aio,
               exercise=lambda cfg, _data: clickhouse_main(ch, work, exercise=lambda db: exercise(db, cfg)))
