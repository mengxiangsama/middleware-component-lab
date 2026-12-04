from contextlib import closing
from pathlib import Path
import sqlite3


def backup_to_new_file(source: Path, destination: Path):
    """Create a disposable SQLite snapshot; caller owns naming and verification."""
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as origin:
            with closing(sqlite3.connect(destination)) as target:
                origin.backup(target, pages=16, sleep=0.05)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
