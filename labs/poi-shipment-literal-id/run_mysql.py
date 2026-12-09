"""Run the import against the shared disposable MySQL fixture with its own CA."""
import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import interrupt, main


def exercise(cfg, data, deps):
    trust = data.parent / "poi-ca.p12"
    password = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "lab-ca", "-file", str(data/"ca.pem"),
                    "-keystore", str(trust), "-storetype", "PKCS12", "-storepass", password],
                   check=True, timeout=12, capture_output=True)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    subprocess.run(["java", "-cp", f"{deps}/*", str(Path(__file__).with_name("ImportMysql.java")),
                    str(deps)], env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, deps = (Path(arg).resolve() for arg in sys.argv[1:])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, deps))
