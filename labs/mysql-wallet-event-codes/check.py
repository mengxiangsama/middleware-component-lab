from contextlib import closing
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

import pymysql

from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, data):
    snapshot = os.environ.get("LAB_WALLET_MODE") == "--snapshot"
    password = secrets.token_hex(20)
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as c:
        c.execute("CREATE DATABASE wallet_codes")
        c.execute("USE wallet_codes")
        for stmt in (HERE / "fixture.sql").read_text().split(";"):
            if stmt.strip():
                c.execute(stmt)
        c.execute("CREATE USER 'wallet_reader'@'127.0.0.1' IDENTIFIED BY %s REQUIRE SSL", (password,))
        c.execute("GRANT SELECT ON wallet_codes.wallet_entry TO 'wallet_reader'@'127.0.0.1'")
        if snapshot:
            poster = secrets.token_hex(20)
            c.execute("CREATE USER 'wallet_poster'@'127.0.0.1' IDENTIFIED BY %s REQUIRE SSL", (poster,))
            c.execute("GRANT INSERT ON wallet_codes.wallet_entry TO 'wallet_poster'@'127.0.0.1'")
    store = data.parent / "java-trust.p12"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "isolated-mysql",
                    "-storetype", "PKCS12", "-storepass", "changeit",
                    "-keystore", str(store), "-file", str(data / "ca.pem")], check=True, timeout=20)
    env = os.environ | {"LAB_DB_PASS": password, "LAB_CA_STORE": store.as_uri()}
    url = f"jdbc:mysql://127.0.0.1:{cfg['port']}/wallet_codes"
    files = [str(HERE / "WalletCodes.java")]
    if snapshot:
        files.append(str(HERE / "VerifySnapshot.java"))
    subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(data.parent), *files],
                   check=True, timeout=30, env=env)
    cp = os.pathsep.join([str(data.parent), os.environ["LAB_CONNECTOR"]])
    subprocess.run(["java", "-cp", cp, "WalletCodes", url], check=True, timeout=30, env=env)
    if snapshot:
        subprocess.run(["java", "-cp", cp, "VerifySnapshot", url], check=True, timeout=30,
                       env=env | {"LAB_POST_PASS": poster})


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
