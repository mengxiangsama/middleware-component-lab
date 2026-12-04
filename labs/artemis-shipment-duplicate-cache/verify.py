"""Run an embedded persistent broker against a throwaway directory."""
from pathlib import Path
import subprocess
from sys import argv
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    if len(argv) != 2:
        raise SystemExit("usage: verify.py /path/to/apache-artemis-2.57.0")
    distro = Path(argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix="artemis-shipment-dedup-") as work:
        directory = Path(work)
        subprocess.run(["java", "-cp", f"{distro}/lib/*",
                        Path(__file__).with_name("Verify.java"), directory],
                       check=True, timeout=35)
    assert not directory.exists()
