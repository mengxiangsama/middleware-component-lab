"""Start only the leased test database and trust its generated CA in Java."""
import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, data, jars):
    trust = data.parent / "lab-ca.p12"
    trust_password = "isolated-fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", trust_password], check=True,
                   timeout=12, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    # Connector/J uses VERIFY_CA on 127.0.0.1, not the host's trust defaults.
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=trust_password)
    deps = os.pathsep.join(str(jars / (line.split()[1].rsplit("/",1)[-1] + ".jar"))
                           for line in (HERE / "artifacts.txt").read_text().splitlines())
    subprocess.run(["java", "--class-path", deps, str(HERE / "Verify.java"),
                    str(HERE / "drilldown.mjs")], env=env, check=True, timeout=45)


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    server, root, lib, jars = (Path(p).resolve() for p in sys.argv[1:])
    main(server, root, lib, exercise=lambda cfg, data: exercise(cfg, data, jars))
