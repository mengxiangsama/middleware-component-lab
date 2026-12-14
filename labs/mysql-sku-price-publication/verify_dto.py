"""Drive the real Java DTO from a private MySQL fixture with a pinned TLS CA."""
from contextlib import closing
import os
from pathlib import Path
import signal
import subprocess
import sys

import pymysql
from verify import interrupt, main
from verify_price import LIVE, ddl


def exercise(cfg, data, jars):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as sql:
        sql.execute("CREATE DATABASE price_dto")
        sql.execute("USE price_dto")
        ddl(sql, "schema.sql")
        ddl(sql, "migrate.sql")
        assert sql.execute(LIVE, (1, "19.99", True, 102, 0)) == 1
        assert sql.execute(LIVE, (1, "3.50", False, 103, 0)) == 1
        assert sql.execute(LIVE, (2, "0.00", True, 201, 0)) == 1
    trust = data.parent / "price-ca.p12"
    pw = "isolated-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", pw], check=True,
                   timeout=12, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=pw)
    here = Path(__file__).resolve().parent
    subprocess.run(["java", "--class-path", str(jars / "*"), str(here / "PriceResponse.java"),
                    str(here / "display-price.sql")], env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, jars = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, jars))
