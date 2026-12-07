import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

FLOCK = shutil.which("flock")
THIS = str(Path(__file__).resolve())
BUSY = 75


def wait_for(path, timeout=4):
    until = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= until:
            raise TimeoutError(path.name)
        time.sleep(0.025)


def wait_lock(path):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        if lock_status(path) == 0:
            return
        time.sleep(0.025)
    raise TimeoutError("owned test lock stayed busy")


def lock_status(path):
    r = subprocess.run([FLOCK, "-n", "-E", str(BUSY), str(path), "true"],
                       timeout=2, check=False)
    if r.returncode not in (0, BUSY):
        raise RuntimeError(f"unexpected flock status: {r.returncode}")
    return r.returncode


def exporter(area):
    # This child has only post-work duties and never touches the protected report.
    (area / "child.ready").touch()
    wait_for(area / "child.stop", timeout=12)
    (area / "child.done").touch()


def job(area):
    # Match shells that let a background child inherit descriptors.
    subprocess.Popen([sys.executable, "-B", THIS, "exporter", str(area)],
                     close_fds=False)
    wait_for(area / "child.ready")
    wait_for(area / "finish.foreground")
    (area / "report.txt").write_text("reconciled_units=8\n", encoding="utf-8")


def run(area, close):
    area.mkdir()
    lock = area / "reconcile.lock"
    command = [FLOCK, "-n", "-E", str(BUSY)]
    if close:
        command.append("--close")
    proc = subprocess.Popen(
        [*command, str(lock), sys.executable, "-B", THIS, "job", str(area)],
        start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for(area / "child.ready")
        assert not (area / "report.txt").exists()
        assert lock_status(lock) == BUSY, "foreground must retain the lock"
        print(f"--close={close}: attempt during reconcile -> {BUSY}")
        (area / "finish.foreground").touch()
        assert proc.wait(timeout=4) == 0
        assert (area / "report.txt").read_text() == "reconciled_units=8\n"
        assert not (area / "child.done").exists()
        expected = 0 if close else BUSY
        assert lock_status(lock) == expected
        print(f"--close={close}: foreground complete, child still alive -> {expected}")
        (area / "child.stop").touch()
        wait_for(area / "child.done")
        wait_lock(lock)
        assert lock.exists()  # Leave the inode in place until the entire fixture is deleted.
    finally:
        # Clean only this test's own session if any member hasn't exited.
        if not (area / "child.done").exists():
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        proc.wait(timeout=3)


def main():
    if not FLOCK:
        raise SystemExit("util-linux flock is required")
    print(subprocess.check_output([FLOCK, "--version"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="reconcile-flock-") as directory:
        root = Path(directory)
        run(root / "inherited", False)
        run(root / "closed", True)
    print("PASS: the reconcile result remains protected; exporter alone does not require a lock")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("job", "exporter"):
        (job if sys.argv[1] == "job" else exporter)(Path(sys.argv[2]))
    else:
        main()
