import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from contextlib import closing, contextmanager

import pymysql

from verify import interrupt, main

HERE = Path(__file__).resolve().parent
STOCK = HERE.parent / "mysql-checkout-reservation"


def wait_ready(path, *processes):
    deadline = time.monotonic() + 18
    while not path.exists():
        if time.monotonic() >= deadline or any(proc.poll() is not None for proc in processes):
            raise RuntimeError("scheduler did not reach " + path.name)
        time.sleep(0.04)


@contextmanager
def child(args, env):
    proc = subprocess.Popen(args, env=env)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def stop_owner(worker):
    if worker.poll() is not None:
        raise RuntimeError("owner exited before SIGKILL")
    worker.kill()
    if worker.wait(timeout=5) != -signal.SIGKILL:
        raise RuntimeError("owner did not exit via SIGKILL")


def crash_case(command, cfg, folder, env, point, clustered):
    ready = folder / ("ready-" + point)
    local_env = dict(env, LAB_STOP_POINT=point, LAB_READY_FILE=str(ready))
    with child([*command, "seed", point], local_env) as owner:
        wait_ready(ready, owner)
        if clustered:
            joined = folder / ("peer-" + point)
            peer_env = dict(env, LAB_PEER_READY=str(joined))
            with child([*command, "peer", point], peer_env) as peer:
                wait_ready(joined, owner, peer)
                stop_owner(owner)
                if point == "paid":
                    # Isolate the state transition after rollback, before automatic recovery.
                    with closing(pymysql.connect(**cfg, database="checkout_lab")) as db, db.cursor() as sql:
                        if sql.execute("UPDATE purchase_order SET status='PAID' "
                                       "WHERE order_id=1 AND status='PENDING'") != 1:
                            raise RuntimeError("payment did not win")
                if peer.wait(timeout=48) != 0:
                    raise RuntimeError("cluster check failed at " + point)
        else:
            stop_owner(owner)
            subprocess.run([*command, "recover", point], env=env, check=True, timeout=27)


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
    kind = {"--jdbc-crash": "RestartCheck", "--ram-misfire": "Check", "--cluster": "ClusterCheck"}[mode]
    sources = [str(HERE / "Check.java"), str(STOCK / "StockCheckout.java")]
    if kind != "Check":
        sources.append(str(HERE / "RestartCheck.java"))
    if kind == "ClusterCheck":
        sources.append(str(HERE / "ClusterCheck.java"))
    subprocess.run(["java", "-m", "jdk.compiler/com.sun.tools.javac.Main", "-cp", classpath,
                    "-d", str(classes), *sources], check=True, timeout=20)
    command = ["java", "-cp", os.pathsep.join((str(classes), classpath)), kind, str(STOCK)]
    if kind == "Check":
        subprocess.run(command, env=env, check=True, timeout=35)
        return

    clustered = kind == "ClusterCheck"
    points = ("before", "after", "paid", "no-request") if clustered else ("before", "after")
    for point in points:
        crash_case(command, cfg, data.parent, env, point, clustered)
        with closing(pymysql.connect(**cfg)) as db, db.cursor() as sql:
            sql.execute("DROP DATABASE checkout_lab")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    mode = sys.argv[1]
    server, base, aio, jars = (Path(arg).resolve() for arg in sys.argv[2:])
    main(server, base, aio, exercise=lambda cfg, data: exercise(cfg, data, jars, mode))
