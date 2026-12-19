"""Exercise this lab only on a disposable local MySQL instance."""
from pathlib import Path
import sys

from verify import exercise


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from lab_mysql_docker import run


if __name__ == "__main__":
    run("coupon-wallet", lambda cfg: exercise(cfg, None))
