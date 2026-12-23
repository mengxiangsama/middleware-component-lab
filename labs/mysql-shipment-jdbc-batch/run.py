"""Run shipment import batch transactions using an isolated MySQL and Connector/J."""
from contextlib import closing
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

import pymysql
from verify import main, interrupt

HERE = Path(__file__).resolve().parent


def exercise(cfg, data):
    fixture_password = secrets.token_hex(20)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("CREATE DATABASE lab")
        c.execute("""CREATE TABLE lab.shipment (
            supplier_id INT NOT NULL,
            order_line VARCHAR(32) COLLATE utf8mb4_0900_bin NOT NULL,
            tracking VARCHAR(32) NOT NULL,
            PRIMARY KEY (supplier_id,order_line)
        ) ENGINE=InnoDB""")
        c.executemany("INSERT INTO lab.shipment VALUES (%s,%s,%s)",
                      [(n,"B","000042") for n in range(1,6)])
        c.execute("CREATE USER 'shipment_import'@'localhost' IDENTIFIED BY %s REQUIRE SSL",(fixture_password,))
        c.execute("GRANT SELECT, INSERT ON lab.shipment TO 'shipment_import'@'localhost'")
    store_path = data.parent/"trust.p12"
    subprocess.run(["keytool","-importcert","-noprompt","-alias","mysql-test-ca",
                    "-file",str(data/"ca.pem"),"-keystore",str(store_path),
                    "-storetype","PKCS12","-storepass","local-fixture-ca"],
                    check=True, capture_output=True, timeout=10)
    subprocess.run(["java","-XX:ActiveProcessorCount=2","-cp",os.environ["LAB_JDBC_JAR"],
                    str(HERE/"ShipmentBatch.java"),str(cfg["port"]),store_path.as_uri()],
                    check=True, timeout=25, cwd=data.parent, text=True, input=fixture_password+"\n")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x) for x in sys.argv[1:]), exercise=exercise)
