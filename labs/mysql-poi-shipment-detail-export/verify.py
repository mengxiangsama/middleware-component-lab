"""Run on an isolated ephemeral MySQL; never use production credentials."""
from contextlib import closing
from pathlib import Path
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
bootstrap = HERE.parent / "mysql-commission-settlement" / "verify.py"
spec = importlib.util.spec_from_file_location("local_mysql", bootstrap)
mysql = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mysql)


def exercise(cfg, _):
    with closing(mysql.pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        print("MySQL", cur.fetchone()[0], flush=True)
        cur.execute("CREATE DATABASE shipment_export")
        cur.execute("USE shipment_export")
        cur.execute("""CREATE TABLE export_order (account_id BIGINT NOT NULL, order_id BIGINT NOT NULL,
            PRIMARY KEY (account_id, order_id)) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE export_line (account_id BIGINT NOT NULL, order_id BIGINT NOT NULL,
            line_id BIGINT NOT NULL, sku VARCHAR(32) NOT NULL, cents BIGINT NOT NULL,
            PRIMARY KEY (account_id, order_id, line_id)) ENGINE=InnoDB""")
        cur.executemany("INSERT INTO export_order VALUES (%s,%s)", [(7, 91), (7, 92), (7, 93), (8, 91)])
        sql = "INSERT INTO export_line VALUES (%s,%s,%s,%s,%s)"
        start = 8_000_000_000_000_000_000
        for first in range(1, 25_001, 500):
            cur.executemany(sql, [(7, 91, start+n, "repeat", n % 11) for n in range(first, first+500)])
        cur.executemany(sql, [(7, 93, start+n, "repeat", 9) for n in (1, 2, 3)])
        cur.execute(sql, (8, 91, start+1, "foreign", 777))

    env = dict(os.environ, LAB_DB_PASSWORD=cfg["password"],
               LAB_JDBC_URL=f"jdbc:mysql://127.0.0.1:{cfg['port']}/shipment_export?sslMode=REQUIRED")
    with tempfile.TemporaryDirectory(prefix="shipment-xlsx-") as run:
        root = Path(run)
        env["XDG_CACHE_HOME"] = str(root / "cache")
        tmp = root / "poi"
        tmp.mkdir()
        subprocess.run(["java", "-Xmx640m", f"-Djava.io.tmpdir={tmp}", "-cp",
                        os.environ["LAB_EXPORT_CP"], str(HERE / "Export.java"), str(root)],
                       env=env, check=True, timeout=80)
        assert not any(p.is_file() for p in tmp.rglob("*")), "POI spool leaked"
        assert {p.name for p in root.iterdir() if p.is_file()} == {
            "all.xlsx", "first-only.xlsx", "complete.xlsx"}
    assert not root.exists()
    print("XLSX and POI spool removed")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, mysql.interrupt)
    mysql.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
