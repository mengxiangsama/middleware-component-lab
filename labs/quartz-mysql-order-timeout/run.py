import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import interrupt, main

HERE = Path(__file__).resolve().parent
STOCK = HERE.parent / "mysql-checkout-reservation"


def exercise(cfg, data, jars):
    trust = data.parent / "quartz-ca.p12"
    password = "local-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "fixture-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust), "-storetype",
                    "PKCS12", "-storepass", password], check=True, timeout=12)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    classes = data.parent / "classes"
    classes.mkdir()
    classpath = os.pathsep.join(str(p) for p in sorted(jars.glob("*.jar")))
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-cp", classpath,
                    "-d", str(classes), str(HERE / "Check.java"), str(STOCK / "StockCheckout.java")],
                   check=True, timeout=20)
    subprocess.run(["java", "-cp", os.pathsep.join((str(classes), classpath)), "Check", str(STOCK)],
                   env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, aio, jars = (Path(arg).resolve() for arg in sys.argv[1:])
    main(server, base, aio, exercise=lambda cfg, data: exercise(cfg, data, jars))
