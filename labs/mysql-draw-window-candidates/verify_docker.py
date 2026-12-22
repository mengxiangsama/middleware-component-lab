"""Run the original and checked candidate-window scenarios on a disposable local MySQL."""
from importlib.metadata import version
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "labs/mysql-commission-settlement"))

from lab_mysql_docker import run
from verify_identity import exercise


def suite(cfg):
    assert version("PyMySQL") == "1.1.2"
    exercise(cfg, None)


if __name__ == "__main__":
    run("draw-window", suite)
