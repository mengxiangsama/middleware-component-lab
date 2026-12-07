from itertools import groupby
import json
import os
from pathlib import Path
import subprocess
import tempfile


SORT = ["sort", "-s", "-t", "\t", "-k1,1"]
ENV = {**os.environ, "LC_ALL": "C"}


def run_sort(*args):
    return subprocess.run([*SORT, *args], env=ENV, capture_output=True, text=True, timeout=5)


def groups(ordered_text):
    rows = [line.split("\t") for line in ordered_text.splitlines()]
    return [(key, sum(int(row[2]) for row in same))
            for key, same in groupby(rows, key=lambda row: row[0])]


def verify_and_publish(inputs, published):
    # Inputs are immutable, completed snapshots under this run's control.
    for fragment in inputs:
        check = run_sort("-c", "--", fragment)
        if check.returncode == 1:
            return False
        check.check_returncode()
    merged = run_sort("-m", "--", *inputs)
    merged.check_returncode()
    ordered = subprocess.run([*SORT, "-c"], env=ENV, input=merged.stdout,
                             capture_output=True, text=True, timeout=5)
    ordered.check_returncode()
    totals = dict(groups(merged.stdout))
    pending = published.with_suffix(".tmp")
    pending.write_text(json.dumps(totals), encoding="utf-8")
    pending.replace(published)
    return True


def main():
    print(subprocess.check_output(["sort", "--version"], text=True, timeout=5).splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="gnu-sort-shipment-") as tmp:
        base = Path(tmp)
        east, west, published = (base / name for name in ("east.tsv", "west.tsv", "published.json"))
        east.write_text("000021\tE1\t2\n000042\tE2\t4\n", encoding="utf-8")
        west.write_text("000057\tW1\t3\n000021\tW2\t7\n", encoding="utf-8")
        published.write_text('{"000021": 2}', encoding="utf-8")
        previous = published.read_bytes()

        unchecked = run_sort("-m", "--", east, west)
        assert unchecked.returncode == 0
        unchecked_groups = groups(unchecked.stdout)
        assert unchecked_groups == [("000021", 2), ("000042", 4), ("000057", 3), ("000021", 7)]
        print("unchecked merge (exit 0), groups:", unchecked_groups)
        print("unchecked overwrite, 000021:", dict(unchecked_groups)["000021"])
        assert run_sort("-c", "--", west).returncode == 1
        assert not verify_and_publish([east, west], published)
        assert published.read_bytes() == previous
        print("guarded merge rejects unsorted west and preserves previous bytes")

        repaired = run_sort("--", west)
        repaired.check_returncode()
        west.write_text(repaired.stdout, encoding="utf-8")
        assert verify_and_publish([east, west], published)
        expected = {"000021": 9, "000042": 4, "000057": 3}
        result = json.loads(published.read_text(encoding="utf-8"))
        assert result == expected and sum(result.values()) == 16
        print("checked merge:", result, "total units:", sum(result.values()))


if __name__ == "__main__":
    main()
