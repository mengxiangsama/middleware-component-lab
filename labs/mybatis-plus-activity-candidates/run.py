"""Launch the real BaseMapper in Java against a disposable MySQL instance."""
from contextlib import closing
from functools import partial
import os
from pathlib import Path
import signal
import subprocess
import sys

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def exercise(cfg, data, classpath, mode):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("CREATE DATABASE compose_lab")
        cur.execute("""CREATE TABLE compose_lab.compose_gift (
            id BIGINT PRIMARY KEY, enabled TINYINT NOT NULL,
            start_ms BIGINT NOT NULL, end_ms BIGINT NULL
        ) ENGINE=InnoDB""")
        now = 1_800_000_000_000
        cur.executemany("INSERT INTO compose_lab.compose_gift VALUES (%s,%s,%s,%s)", [
            (101, 1, now - 10, None),
            (102, 1, now - 10, now),
            (103, 1, now - 10, now - 1),
            (104, 1, now + 1, None),
            (105, 0, now - 10, None),
            (106, 1, now, now + 10),
        ])
        if mode == "snapshot":
            cur.execute("USE compose_lab")
            for statement in (LAB / "snapshot.sql").read_text().split(";"):
                if statement.strip():
                    cur.execute(statement)
    trust = data.parent / "activity-ca.p12"
    password = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", password], check=True, timeout=12)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    entry = str(LAB / "Verify.java")
    if mode in ("pages", "snapshot"):
        entrypoint = "Paging" if mode == "pages" else "SnapshotHttp"
        sources = [entry, str(LAB / (entrypoint + ".java"))]
        if mode == "snapshot":
            sources.append(str(LAB / "Snapshot.java"))
        classes = data.parent / "classes"
        classes.mkdir()
        subprocess.run(["javac", "-proc:none", "--class-path", classpath, "-d", str(classes),
                        *sources], check=True, timeout=30)
        classpath = str(classes) + os.pathsep + classpath
        entry = entrypoint
    subprocess.run(["java", "--class-path", classpath, entry], env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    mode = sys.argv[1]
    if mode not in ("base", "pages", "snapshot"):
        raise SystemExit("expected base, pages or snapshot")
    server, base, lib, *jars = (Path(x).resolve() for x in sys.argv[2:])
    main(server, base, lib, exercise=partial(exercise, mode=mode, classpath=os.pathsep.join(map(str, jars))))
