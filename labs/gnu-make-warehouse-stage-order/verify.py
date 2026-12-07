#!/usr/bin/env python3
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

MAKEFILE = Path(__file__).with_name("Makefile")
FIRST = "sku,available\nSKU-42,8\n"
SECOND = "sku,available\nSKU-42,0\n"

with TemporaryDirectory(prefix="make-warehouse-stage-") as directory:
    base = Path(directory)
    shutil.copyfile(MAKEFILE, base / "Makefile")
    source = base / "orders.csv"
    strict = base / "stage/strict.csv"
    naive = base / "stage/naive.csv"
    recipes = base / "recipe.log"
    stage = base / "stage"

    def run(*args, expected=0):
        p = subprocess.run(["make", "--no-print-directory", *args], text=True,
                           capture_output=True, cwd=base, timeout=10)
        assert p.returncode == expected, p
        return p

    def set_mtime(path, offset):
        # Fix the relative ordering without sleep or dependence on fast filesystem clocks.
        second = 1_700_000_000 + offset
        os.utime(path, (second, second))

    assert not stage.exists()
    source.write_text(FIRST)
    set_mtime(source, 0)
    run("stage/strict.csv", "stage/naive.csv")
    assert recipes.read_text().splitlines() == ["strict", "naive"]
    assert strict.read_text() == naive.read_text() == FIRST

    set_mtime(strict, 10)
    set_mtime(naive, 10)
    (stage / "unrelated-note.txt").write_text("sibling export")
    set_mtime(stage, 20)
    run("-q", "stage/strict.csv")
    run("-q", "stage/naive.csv", expected=1)
    run("stage/strict.csv", "stage/naive.csv")
    assert recipes.read_text().splitlines() == ["strict", "naive", "naive"]
    assert strict.read_text() == naive.read_text() == FIRST

    set_mtime(naive, 25)
    source.write_text(SECOND)
    set_mtime(source, 30)
    run("-q", "stage/strict.csv", expected=1)
    run("-q", "stage/naive.csv", expected=1)
    run("stage/strict.csv", "stage/naive.csv")
    assert recipes.read_text().splitlines() == ["strict", "naive", "naive", "strict", "naive"]
    assert strict.read_text() == naive.read_text() == SECOND

version = subprocess.check_output(["make", "--version"], text=True).splitlines()[0]
print(f"{version}; initial=created; unrelated_file=strict0/naive1 rebuild; "
      "input_revision=strict1/naive1 rebuild; available=8->8->0; "
      f"temp_removed={not base.exists()}")
