import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from contextlib import closing

import pymysql

from verify import interrupt, main

HERE = Path(__file__).resolve().parent
STOCK = HERE.parent / "mysql-checkout-reservation"


def exercise(cfg, data, jars, mode):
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
    kind = "RestartCheck" if mode == "--jdbc-crash" else "Check"
    sources = [str(HERE / "Check.java"), str(STOCK / "StockCheckout.java")]
    if kind == "RestartCheck":
        sources.append(str(HERE / "RestartCheck.java"))
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-cp", classpath,
                    "-d", str(classes), *sources], check=True, timeout=20)
    command = ["java", "-cp", os.pathsep.join((str(classes), classpath)), kind, str(STOCK)]
    if kind == "Check":
        subprocess.run(command, env=env, check=True, timeout=35)
        return

    for point in ("before", "after"):
        # Two fresh business fixtures in one dedicated loopback instance.
        ready = data.parent / ("ready-" + point)
        local_env = dict(env, LAB_STOP_POINT=point, LAB_READY_FILE=str(ready))
        with subprocess.Popen([*command, "seed", point], env=local_env) as worker:
            try:
                deadline = time.monotonic() + 18
                while not ready.exists():
                    if time.monotonic() >= deadline or worker.poll() is not None:
                        raise RuntimeError("worker did not reach " + point + " commit boundary")
                    time.sleep(0.04)
                worker.kill()
                if worker.wait(timeout=5) != -signal.SIGKILL:
                    raise RuntimeError("worker did not exit via SIGKILL")
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait(timeout=5)
        subprocess.run([*command, "recover", point], env=env, check=True, timeout=27)
        with closing(pymysql.connect(**cfg)) as db, db.cursor() as sql:
            sql.execute("DROP DATABASE checkout_lab")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    mode = sys.argv[1]
    server, base, aio, jars = (Path(arg).resolve() for arg in sys.argv[2:])
    main(server, base, aio, exercise=lambda cfg, data: exercise(cfg, data, jars, mode))
