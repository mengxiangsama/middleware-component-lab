"""Run the import against the shared disposable MySQL fixture with its own CA."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

from verify import interrupt, main


def exercise(cfg, data, deps, mode):
    trust = data.parent / "poi-ca.p12"
    password = "fixture-public-ca"
    subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "lab-ca", "-file", str(data/"ca.pem"),
                    "-keystore", str(trust), "-storetype", "PKCS12", "-storepass", password],
                   check=True, timeout=12, capture_output=True)
    env = dict(os.environ, LAB_JDBC_PORT=str(cfg["port"]), LAB_JDBC_PASSWORD=cfg["password"],
               LAB_JDBC_TRUST=trust.as_uri(), LAB_JDBC_TRUST_PASSWORD=password)
    lab = Path(__file__).resolve().parent
    if mode in {"--upload", "--receipt"}:
        classes = deps / "classes"
        classes.mkdir()
        # Some Java 21 runtimes expose jdk.compiler but not a separate javac launcher.
        javac = shutil.which("javac")
        compiler = [javac] if javac else [
            "java", "-m", "jdk.compiler/com.sun.tools.javac.Main"
        ]
        jars = os.pathsep.join(str(path) for path in sorted(deps.glob("*.jar")))
        entry = "UploadHttp" if mode == "--upload" else "ImportReceipt"
        subprocess.run([*compiler, "-encoding", "UTF-8", "-cp", jars, "-d", str(classes),
                        str(lab/"ImportMysql.java"), str(lab/f"{entry}.java")], check=True, timeout=25)
        command = ["java", f"-Djava.io.tmpdir={deps}", "-cp", f"{classes}:{deps}/*", entry, str(deps)]
    else:
        command = ["java", "-cp", f"{deps}/*", str(lab/"ImportMysql.java"), str(deps)]
    subprocess.run(command, env=env, check=True, timeout=55)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, deps = (Path(arg).resolve() for arg in sys.argv[1:5])
    mode = sys.argv[5] if len(sys.argv) > 5 else "--mysql"
    if mode not in {"--mysql", "--upload", "--receipt"} or len(sys.argv) > 6:
        raise SystemExit("expected --mysql, --upload or --receipt")
    main(server, base, lib, exercise=lambda cfg, data: exercise(cfg, data, deps, mode))
