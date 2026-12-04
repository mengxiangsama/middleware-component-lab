from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile


def verify(root: Path, crash: bool):
    lock_path, journal_path = root / "warehouse.lock", root / "journal.txt"
    command = [sys.executable, "-B", str(Path(__file__).with_name("reconcile.py")),
               str(lock_path), str(journal_path)]
    with subprocess.Popen(command + ["hold"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as owner:
        try:
            assert select.select([owner.stdout], [], [], 3)[0], "owner readiness timed out"
            assert owner.stdout.readline().strip() == "acquired"
            inode = lock_path.stat().st_ino
            contender = subprocess.run(command + ["publish"], capture_output=True,
                                       text=True, timeout=3, check=False)
            assert (contender.returncode, contender.stdout.strip()) == (75, "busy")
            assert not journal_path.exists(), "overlapping process wrote journal"
            if crash:
                owner.kill()
                assert owner.wait(timeout=3) == -signal.SIGKILL
            else:
                owner.stdin.write("\n")
                owner.stdin.flush()
                assert owner.wait(timeout=3) == 0
            assert lock_path.stat().st_ino == inode, "lock path must remain on same inode"
            retry = subprocess.run(command + ["publish"], capture_output=True,
                                   text=True, timeout=3, check=True)
            assert retry.stdout.strip() == "published"
            assert journal_path.read_text() == "reconciled S-101: 120 cents\n"
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=3)


def main():
    for crash in (False, True):
        with tempfile.TemporaryDirectory() as temp:
            verify(Path(temp), crash)
        print(f"crash={crash}: overlap rejected, next process acquired same lock inode, one journal row")


if __name__ == "__main__":
    main()
