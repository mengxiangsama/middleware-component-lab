from pathlib import Path
import fcntl
import sys


def run(lock_path: Path, journal_path: Path, operation: str) -> int:
    # All cooperating processes open the same path. Do not unlink it after use.
    with lock_path.open("a+b") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("busy", flush=True)
            return 75
        if operation == "hold":
            print("acquired", flush=True)
            sys.stdin.readline()  # fixture only; real jobs run and close the lock descriptor
        elif operation == "publish":
            with journal_path.open("a", encoding="utf-8") as journal:
                journal.write("reconciled S-101: 120 cents\n")
            print("published", flush=True)
        else:
            raise ValueError(operation)
    return 0


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]))
