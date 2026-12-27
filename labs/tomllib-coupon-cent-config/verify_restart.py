"""Restart a single-coupon preview with a rolled-back candidate file."""
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from preview import Preview, StoredPreview
from verify_preview import check, config


def verify(root):
    db = root / "coupon.db"
    path = root / "coupon.toml"
    v1 = config(1, "0.29", '["A"]')
    v2 = config(2, "1.00", '["B"]')
    cart = [(1, "A", 29), (2, "B", 99)]
    path.write_text(v1, encoding="utf-8")
    reject = TestCase().assertRaises
    reject(sqlite3.OperationalError, StoredPreview(db).quote_cart, cart)
    check(db.exists(), False)
    stored = StoredPreview.bootstrap(db, path)
    memory = Preview(path)
    check(stored.quote_cart(cart), (1, 29, True))
    path.write_text(v2, encoding="utf-8")
    check(memory.reload(path), True)
    check(memory.quote_cart(cart), (2, 99, False))

    def during_change():
        yield cart[0]
        # Exit without interpreter cleanup immediately after the committed update.
        child = ("import os, sys; from preview import StoredPreview; "
                 "changed = StoredPreview(sys.argv[1]).reload(sys.argv[2]); "
                 "os._exit(0 if changed else 1)")
        subprocess.run([sys.executable, "-B", "-c", child, str(db), str(path)],
                       cwd=Path(__file__).resolve().parent, check=True, timeout=8)
        yield cart[1]

    check(stored.quote_cart(during_change()), (1, 29, True))
    path.write_text(v1, encoding="utf-8")
    check(Preview(path).quote_cart(cart), (1, 29, True))
    reopened = StoredPreview(db)
    reject(ValueError, reopened.reload, path)
    reject(sqlite3.OperationalError, StoredPreview.bootstrap, db, path)
    check(reopened.quote_cart(cart), (2, 99, False))
    print("inflight=v1 memory_restart=29/29:YES stored_restart=99/100:NO")
    for bad in (config(2, "0.99", '["B"]'), config(3, "0.991", '["B"]')):
        path.write_text(bad, encoding="utf-8")
        reject(ValueError, reopened.reload, path)
        check(stored.quote_cart(cart), (2, 99, False))
    path.write_text(v2, encoding="utf-8")
    check(reopened.reload(path), False)
    path.write_text(config(3, "0.99", '["B"]'), encoding="utf-8")
    check(reopened.reload(path), True)
    path.unlink()
    check(StoredPreview(db).quote_cart(cart), (3, 99, True))
    print("missing_db=blocked conflict=blocked replay=unchanged v3=99/99:YES")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(directory))
