"""Exercise real HikariCP/Connector-J against the private MySQL fixture."""
from contextlib import closing
import os
from pathlib import Path
import signal
import subprocess
import sys

import pymysql
from verify import execute, interrupt, main


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not the expected isolated MySQL")
        print("MySQL", version, flush=True)
        execute(db, "CREATE DATABASE report_zone_lab")
        execute(db, "USE report_zone_lab")
        execute(db, "SET SESSION time_zone = '+00:00'")
        execute(db, """CREATE TABLE payment (
            id INT PRIMARY KEY, paid_at TIMESTAMP NOT NULL, cents INT NOT NULL,
            INDEX (paid_at)) ENGINE=InnoDB""")
        execute(db, """INSERT INTO payment VALUES
            (1,'2026-12-21 15:59:59',30), (2,'2026-12-21 16:00:00',70),
            (3,'2026-12-22 15:59:59',60), (4,'2026-12-22 16:00:00',90)""")
        db.commit()
    url = (f"jdbc:mysql://127.0.0.1:{config['port']}/report_zone_lab"
           "?sslMode=REQUIRED&connectTimeout=3000&socketTimeout=8000")
    subprocess.run(["java", "--class-path", sys.argv[4],
                    str(Path(__file__).with_name("Verify.java")), url],
                   env=dict(os.environ, LAB_MYSQL_PASSWORD=config["password"]),
                   timeout=45, check=True)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
