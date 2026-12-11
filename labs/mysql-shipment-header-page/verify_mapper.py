"""Run the mapper on the same MySQL fixtures while the exclusion table still has NULL."""
from functools import partial
import os
from pathlib import Path
import signal
import subprocess
import sys

from verify import interrupt, main
from verify_export import exercise

HERE = Path(__file__).resolve().parent


def run_mapper(cfg, data, classpath):
    trust = data.parent / "mapper-ca.p12"
    password = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "mysql-lab-ca",
                    "-file", str(data/"ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", password], check=True,
                   timeout=12, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    subprocess.run(["java", "--class-path", classpath, str(HERE/"VerifyMapper.java"),
                    str(HERE/"ShipmentExportMapper.xml")], env=env, check=True, timeout=35)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, mybatis, connector = (Path(x).resolve() for x in sys.argv[1:])
    followup = partial(run_mapper, classpath=os.pathsep.join(map(str,(mybatis,connector))))
    main(server,base,lib,exercise=partial(exercise,followup=followup))
