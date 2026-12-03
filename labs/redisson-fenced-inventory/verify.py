"""Start Valkey on loopback and verify fenced writes in an H2 inventory row."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4


LAB = Path(__file__).resolve().parent
ROOT = LAB.parent.parent
VALKEY = "valkey/valkey:9.2.1-alpine@sha256:3ad5a213cb1bc2fd4a113c89b6248a88655a6bf1dda69519d04e03cd3e3d2742"


def wait_ready(name):
    deadline = monotonic() + 30
    while monotonic() < deadline:
        result = subprocess.run(["docker", "exec", name, "valkey-cli", "PING"],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and result.stdout.strip() == "PONG":
            return
        sleep(0.25)
    subprocess.run(["docker", "logs", "--tail", "25", name], timeout=10)
    raise RuntimeError("Valkey did not answer PING within 30 seconds")


def main():
    name = "mcl-redisson-fenced-" + uuid4().hex[:8]
    with TemporaryDirectory(prefix="mcl-redisson-fenced-build-") as build:
        try:
            subprocess.run(["docker", "run", "--detach", "--rm", "--name", name, "--tmpfs", "/data",
                            "--publish", "127.0.0.1::6379", VALKEY, "valkey-server", "--save", "",
                            "--appendonly", "no", "--protected-mode", "no"],
                           check=True, stdout=subprocess.DEVNULL, timeout=300)
            wait_ready(name)
            binding = subprocess.check_output(["docker", "port", name, "6379/tcp"], text=True, timeout=5).strip()
            if not binding.startswith("127.0.0.1:"):
                raise RuntimeError("Valkey must be published on loopback")
            subprocess.run(["docker", "exec", name, "valkey-server", "--version"], check=True, timeout=10)
            subprocess.run([str(ROOT / "mvnw"), "-B", "-ntp", "-f", str(LAB / "pom.xml"),
                            f"-Dlab.valkey=redis://{binding}", f"-Dlab.buildDir={build}", "test"],
                           cwd=ROOT, check=True, timeout=180)
        finally:
            subprocess.run(["docker", "stop", "--time", "5", name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)


if __name__ == "__main__":
    main()
