"""Supply an isolated MySQL 8.0 fixture and trusted local CA to the Java verification."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

from verify import interrupt, main


def exercise(cfg, data, work):
    trust = work / "lab-ca.p12"
    secret = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "lab-ca",
                    "-file", str(data / "ca.pem"), "-keystore", str(trust),
                    "-storetype", "PKCS12", "-storepass", secret],
                   check=True, timeout=12, capture_output=True)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=secret)
    classes = work / "classes"
    classes.mkdir()
    jars = os.pathsep.join(str(path) for path in sorted((work / "jars").glob("*.jar")))
    javac = shutil.which("javac")
    compiler = [javac] if javac else ["java", "-m", "jdk.compiler/com.sun.tools.javac.Main"]
    subprocess.run([*compiler, "-encoding", "UTF-8", "-cp", jars, "-d", str(classes),
                    str(Path(__file__).with_name("Verify.java")),
                    str(Path(__file__).with_name("VerifyStream.java"))], check=True, timeout=25)
    subprocess.run(["java", f"-Djava.io.tmpdir={work}", "-cp", os.pathsep.join((str(classes), jars)),
                    "Verify", str(classes)], env=env, check=True, timeout=55)


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    server, base, lib, work = (Path(arg).resolve() for arg in sys.argv[1:])
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, work))
