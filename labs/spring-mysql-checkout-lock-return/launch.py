"""Run the Java check against the existing scratch MySQL launcher."""
import os
from pathlib import Path
import signal
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "mysql-commission-settlement"))
from verify import interrupt, main


def exercise(config, _data):
    port = config["port"]
    env = dict(os.environ,
               LAB_JDBC=f"jdbc:mysql://127.0.0.1:{port}/?sslMode=REQUIRED&connectTimeout=5000&socketTimeout=10000",
               LAB_USER=config["user"], LAB_PASSWORD=config["password"])
    # REQUIRED is for this disposable loopback server. Production needs verified identity.
    # Programmatic Spring transaction callbacks, not AOP proxy or Boot auto-configuration.
    subprocess.run(["java", "-cp", sys.argv[4], str(here / "Verify.java")],
                   env=env, check=True, timeout=55)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
