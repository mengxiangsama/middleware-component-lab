import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def run(path, *options):
    subprocess.run(["make", "-s", *options], cwd=path, check=True, timeout=8)


def verify_pair(path, generation, should_match):
    body = (path / "report.csv").read_bytes()
    manifest = json.loads((path / "report.manifest.json").read_text())
    expected = f"generation,tracking,units\n{generation},000021,2\n{generation},000042,5\n".encode()
    assert body == expected
    assert (manifest["rows"], manifest["units"]) == (2, 7)
    assert (manifest["sha256"] == hashlib.sha256(body).hexdigest()) is should_match
    assert (manifest["generation"] == generation) is should_match


with tempfile.TemporaryDirectory(prefix="make-shipment-pair-") as parent:
    for mode in ("independent", "grouped"):
        path = Path(parent) / mode
        path.mkdir()
        shutil.copy(HERE / "generate.py", path)
        (path / "input.csv").write_text("tracking,units\n000021,2\n000042,5\n")
        if mode == "independent":
            (path / "Makefile").write_text(
                'report.csv report.manifest.json: input.csv generate.py\n\tpython3 generate.py "$@"\n')
            run(path, "-j1", "report.csv", "report.manifest.json")
            assert (path / "sequence").read_text() == "2"
            verify_pair(path, generation=1, should_match=False)
        else:
            shutil.copy(HERE / "Makefile", path)
            run(path, "-j2", "report.csv", "report.manifest.json")
            assert (path / "sequence").read_text() == "1"
            verify_pair(path, generation=1, should_match=True)
            run(path, "-j2", "report.csv", "report.manifest.json")
            assert (path / "sequence").read_text() == "1"
            (path / "report.manifest.json").unlink()
            run(path, "-j2", "report.manifest.json")
            assert (path / "sequence").read_text() == "2"
            verify_pair(path, generation=2, should_match=True)
            (path / "report.csv").unlink()
            run(path, "-j2", "report.csv")
            assert (path / "sequence").read_text() == "3"
            verify_pair(path, generation=3, should_match=True)

print(subprocess.check_output(["make", "--version"], text=True).splitlines()[0])
print("independent targets: 2 recipe runs and mismatched hashes")
print("grouped: 1 initial run, 0 extra for unchanged inputs, either missing output rebuilds both; 2 rows/7 units")
