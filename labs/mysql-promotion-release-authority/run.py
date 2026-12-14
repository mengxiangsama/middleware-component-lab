"""Run publisher and cold subscriber as separate JVMs on one isolated MySQL."""
import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, data, jar):
    root = data.parent
    trust = root / "fixture-ca.p12"
    password = "local-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "fixture-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust), "-storetype",
                    "PKCS12", "-storepass", password], check=True, timeout=12)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    classes = root / "classes"
    classes.mkdir()
    sources = (HERE / "ReleaseCheck.java", HERE.parent / "jdk-localized-template-reload" / "Verify.java",
               HERE.parent / "mysql-checkout-reservation" / "StockCheckout.java")
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-cp", str(jar),
                    "-d", str(classes), *(str(p) for p in sources)], check=True, timeout=20)
    for mode in ("publish", "cold"):
        subprocess.run(["java", "-cp", os.pathsep.join((str(classes), str(jar))), "ReleaseCheck",
                        mode, str(root / "rollback.properties")], env=env, check=True, timeout=18)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, jar = (Path(x).resolve() for x in sys.argv[1:])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, jar))
