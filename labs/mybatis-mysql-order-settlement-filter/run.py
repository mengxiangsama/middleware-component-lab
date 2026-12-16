"""Run the real MyBatis XML mapper against an isolated TLS MySQL."""
import os
import signal
import subprocess
import sys
from contextlib import closing
from functools import partial
from pathlib import Path

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def exercise(cfg, data, jars):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("CREATE DATABASE settlement_lab")
        cur.execute("USE settlement_lab")
        for statement in (LAB / "schema.sql").read_text().split(";"):
            if statement.strip():
                cur.execute(statement)
    trust = data.parent / "ca.p12"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust), "-storetype",
                    "PKCS12", "-storepass", "fixture-public-ca"], check=True, timeout=12)
    env = dict(os.environ, LAB_PORT=str(cfg["port"]), LAB_PASSWORD=cfg["password"],
               LAB_TRUST=trust.as_uri())
    subprocess.run(["java", "--class-path", os.pathsep.join(map(str, sorted(jars.glob("*.jar")))),
                    str(LAB / "Verify.java"), str(LAB / "Orders.xml")], env=env,
                   check=True, timeout=40)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    binary, base, aio, jars = (Path(x).resolve() for x in sys.argv[1:])
    main(binary, base, aio, exercise=partial(exercise, jars=jars))
