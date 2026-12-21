"""Serialize one report on one Linux host with one stable, shared lock path."""
import fcntl

from rebuild import publish


def publish_on_host(db, lock_path, batch, **kwargs):
    # Never unlink a live lock file: a new inode at the same path is another lock.
    with lock_path.open("a+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        return publish(db, batch, **kwargs)
