"""Local Linux example: reserve a SQLite snapshot before releasing selection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import fcntl
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event

from verify import ROWS_7, ROWS_8, db_path, opened, point, publish, rows, seed


@contextmanager
def locked(path, how):
    # Keep each lock inode for the life of the coordination namespace.
    with path.open("a+b") as lockfile:
        fcntl.flock(lockfile, how)
        yield
    # Close drops the lock; do not unlink the lock file.


def gate(root):
    return root / "retirement.gate"


def lease(root, revision):
    return db_path(root, revision).with_suffix(".lease")


def protected_publish(root, revision, expected):
    # The single publisher builds a fresh higher revision before taking the gate.
    with locked(gate(root), fcntl.LOCK_EX):
        publish(root, revision, expected)


@contextmanager
def read_snapshot(root, approved_version=None, *, before_open=lambda _: None):
    # Explicit versions must come from a trusted previously published job receipt.
    with ExitStack() as hold:
        with locked(gate(root), fcntl.LOCK_SH):
            current = point(root)
            revision = current if approved_version is None else approved_version
            if revision > current or not db_path(root, revision).is_file():
                raise FileNotFoundError(f"report {revision} unavailable")
            hold.enter_context(locked(lease(root, revision), fcntl.LOCK_SH))
        before_open(revision)
        with opened(root, revision) as db:
            yield revision, rows(db)
        # Release after the database read/close; streaming exports hold it to the end.


def reclaim_eligible(root, revision):
    """Call only for a specific version already eligible under the retention policy."""
    with locked(gate(root), fcntl.LOCK_EX):
        if revision >= point(root):
            return "current-or-future"
        try:
            with locked(lease(root, revision), fcntl.LOCK_EX | fcntl.LOCK_NB):
                path = db_path(root, revision)
                if not path.is_file():
                    return "absent"
                path.unlink()
                return "removed"
        except BlockingIOError:
            return "in-use"


def fixture(root):
    seed(root, 7, ROWS_7)
    seed(root, 8, ROWS_8)
    protected_publish(root, 7, ROWS_7)


def unprotected_control(root):
    fixture(root)
    selected = point(root)  # A request pauses before opening that file.
    protected_publish(root, 8, ROWS_8)
    assert reclaim_eligible(root, selected) == "removed"
    try:
        with opened(root, selected):
            raise AssertionError("unprotected reader should not find the retired file")
    except sqlite3.OperationalError as error:
        assert error.sqlite_errorcode == sqlite3.SQLITE_CANTOPEN
    print("unprotected: selected v7, v8 published, v7 removed before open (SQLITE_CANTOPEN)")


def protected_control(root):
    fixture(root)
    reserved = Event()
    proceed = Event()

    def pause(revision):
        assert revision == 7
        reserved.set()
        assert proceed.wait(5)

    def old_request():
        with read_snapshot(root, before_open=pause) as result:
            return result

    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(old_request)
        try:
            assert reserved.wait(5)
            protected_publish(root, 8, ROWS_8)
            assert reclaim_eligible(root, 7) == "in-use"
            assert reclaim_eligible(root, 8) == "current-or-future"
            with read_snapshot(root) as latest:
                assert latest == (8, ROWS_8)
            with read_snapshot(root, approved_version=7) as original:
                assert original == (7, ROWS_7)
        finally:
            proceed.set()
        assert old.result(timeout=5) == (7, ROWS_7)
    assert reclaim_eligible(root, 7) == "removed"
    try:
        with read_snapshot(root, approved_version=7):
            raise AssertionError("retired explicit version must not fall back to v8")
    except FileNotFoundError:
        pass
    assert not db_path(root, 7).exists() and lease(root, 7).exists()
    print("protected: retained v7/000021+000042 through open; new requests got v8/000021+000088")
    print("after release: v7 removed; explicit v7 unavailable, never substituted with v8")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="snapshot-retirement-") as root:
        for side, check in (("unsafe", unprotected_control), ("safe", protected_control)):
            case = Path(root) / side
            case.mkdir()
            check(case)
    print(f"SQLite {sqlite3.sqlite_version}; each report two rows, 200 cents")
