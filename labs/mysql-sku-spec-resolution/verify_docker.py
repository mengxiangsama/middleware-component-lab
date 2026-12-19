"""Exercise this lab only on a disposable local MySQL instance."""
from pathlib import Path
import sys

from check import exercise
from check_cart import exercise_cart


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from lab_mysql_docker import run


def verify(cfg):
    exercise(cfg, None)
    exercise_cart(cfg)


if __name__ == "__main__":
    run("sku-cart", verify)
