"""Run the JDBC timezone check against the existing scratch MySQL launcher."""
import os
from pathlib import Path
import signal
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "mysql-commission-settlement"))
from verify import interrupt, main
from contextlib import closing
import pymysql


def exercise(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SET GLOBAL time_zone='+08:00'")
    port = config["port"]
    env = dict(os.environ,
               LAB_JDBC=f"jdbc:mysql://127.0.0.1:{port}/?sslMode=REQUIRED&connectTimeout=5000&socketTimeout=10000",
               LAB_USER=config["user"], LAB_PASSWORD=config["password"])
    # REQUIRED is for this disposable loopback server. Production needs verified identity.
    subprocess.run(["java", "-cp", sys.argv[4], str(here / "Verify.java")],
                   env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
