"""Run the Task dependency test with fresh synthetic warehouse data."""

import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


TASKFILE = Path(__file__).with_name("Taskfile.yml")
HEADER = "warehouse,direction,units\n"
OUTPUTS = ("inbound.total", "outbound.total", "manifest.txt")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run_assemble(task, directory, rows):
    directory.mkdir()
    shutil.copyfile(TASKFILE, directory / "Taskfile.yml")
    (directory / "shipments.csv").write_text(HEADER + rows)
    return subprocess.run([task, "--color=false", "assemble"], cwd=directory,
                          capture_output=True, text=True, timeout=15)


def validate_count(directory):
    calls = (directory / "validation.log").read_text().splitlines()
    require(calls == ["validate-input"], f"Expected one shared input validation, got {calls}")


def verify(task):
    with TemporaryDirectory(prefix="taskfile-warehouse-reports-") as work:
        root = Path(work)
        valid = root / "valid"
        result = run_assemble(task, valid, "north,inbound,7\nnorth,outbound,4\nsouth,inbound,3\n")
        require(result.returncode == 0, result.stderr)
        validate_count(valid)
        require((valid / "inbound.total").read_text() == "10\n", "The inbound total must be 10")
        require((valid / "outbound.total").read_text() == "4\n", "The outbound total must be 4")
        require((valid / "manifest.txt").read_text() == "inbound=10\noutbound=4\n",
                "Assembly should include both completed reports")
        print("Valid input: one validation; inbound=10, outbound=4; manifest produced")

        invalid = root / "invalid"
        result = run_assemble(task, invalid, "north,inbound,7\nsouth,unknown,3\n")
        require(result.returncode != 0 and "invalid shipment row 3" in result.stderr, result.stderr)
        validate_count(invalid)
        remaining = [name for name in OUTPUTS if (invalid / name).exists()]
        require(not remaining, f"Invalid input produced report artifacts: {remaining}")
        print("Invalid input: shared validation failed; neither report nor manifest was produced")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", default="task", help="path to the Task CLI or its name on PATH")
    cli = shutil.which(parser.parse_args().task)
    if not cli:
        parser.error("Task CLI not found; pass --task or add it to PATH")
    print(subprocess.check_output([cli, "--version"], text=True, timeout=5).strip())
    verify(cli)
