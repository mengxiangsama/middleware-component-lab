"""Run Java source against a private, real loopback MySQL instance."""
from contextlib import closing
import os
from pathlib import Path
import signal
import subprocess
import sys

import pymysql
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not the pinned isolated MySQL")
        print(f"MySQL {version}", flush=True)
        execute(db, "CREATE DATABASE cart_switch_lab")
        execute(db, "USE cart_switch_lab")
        for sql in (HERE / "schema.sql").read_text().split(";"):
            if sql.strip():
                execute(db, sql)
    args = ["java"]
    if os.environ.get("LAB_JAVA_ASSERT") == "1":
        args.append("-ea")
    url = (
        f"jdbc:mysql://127.0.0.1:{config['port']}/cart_switch_lab"
        "?sslMode=REQUIRED&connectTimeout=3000&socketTimeout=10000"
    )
    subprocess.run([*args, "--class-path", sys.argv[4], str(HERE / "Verify.java"), url],
                   env=dict(os.environ, LAB_MYSQL_PASSWORD=config["password"]),
                   timeout=35, check=True)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
