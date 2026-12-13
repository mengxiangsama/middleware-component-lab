"""Run real Connector/J against a one-use MySQL/TLS fixture."""
import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import CORE, seed


HERE = Path(__file__).resolve().parent


def run(config, data, jar):
    seed(config, data)
    trust = data.parent / "tls-ca.p12"
    trust_password = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "fixture-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust), "-storetype", "PKCS12",
                    "-storepass", trust_password], check=True, timeout=12,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = dict(os.environ, LAB_JDBC_PORT=str(config["port"]), LAB_JDBC_PASSWORD=config["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=trust_password)
    subprocess.run(["java", "--class-path", str(jar), str(HERE / "VersionedBoxPages.java"),
                    str(HERE / "page.sql")], check=True, timeout=40, env=env)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, CORE["interrupt"])
    server, base, lib, jar = (Path(x).resolve() for x in sys.argv[1:])
    CORE["main"](server, base, lib, exercise=lambda cfg, data: run(cfg, data, jar))
