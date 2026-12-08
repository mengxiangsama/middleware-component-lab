"""Start isolated MySQL and run the Java checkout lab with its ephemeral CA."""
import os
import signal
import subprocess
import sys
from pathlib import Path

from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, data, jar, mode):
    trust = data.parent / "checkout-ca.p12"
    trust_password = "local-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", trust_password],
                   check=True, timeout=12, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=trust_password)
    subprocess.run(["java", "--class-path", str(jar), str(HERE / "StockCheckout.java"), str(HERE), *mode],
                   env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, jar = (Path(x).resolve() for x in sys.argv[1:5])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, jar, sys.argv[5:]))
