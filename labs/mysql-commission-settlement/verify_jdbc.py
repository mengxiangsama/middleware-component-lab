#!/usr/bin/env python3
"""Start the existing isolated MySQL fixture and run a real Connector/J client."""
import os
from pathlib import Path
import signal
import subprocess
import sys

import verify


def exercise(cfg, data, jar):
    here = Path(__file__).resolve().parent
    trust = data.parent / "tls-ca.p12"
    trust_password = "local-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", trust_password],
                   check=True, timeout=12, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=trust_password)
    subprocess.run(["java", "--class-path", str(jar), str(here / "VerifyJdbc.java")],
                   env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, verify.interrupt)
    server, base, lib, jar = (Path(x).resolve() for x in sys.argv[1:])
    verify.main(server, base, lib, exercise=lambda config, data: exercise(config, data, jar))
