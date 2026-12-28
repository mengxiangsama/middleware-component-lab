"""Read-only reconciliation for a small frozen generation and a sealed local issue ledger."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3


class Hold(Exception):
    """Do not carry any quota forward until both records agree."""


def carry_candidate(path, generation, read_hash):
    if type(generation) is not str or not generation.strip():
        raise Hold("missing generation")
    fields = dict(read_hash(generation))
    frozen = re.fullmatch(r"frozen:(0|[1-9][0-9]{0,6})", fields.pop("remaining_v2", ""))
    if not frozen:
        raise Hold("not frozen")
    left = int(frozen[1])
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        header = db.execute("SELECT quota, closed FROM campaign WHERE generation=?",
                            (generation,)).fetchone()
        if not header or header[1] != 1 or type(header[0]) is not int or not 0 <= header[0] <= 1000000:
            raise Hold("unsealed ledger")
        issued = voided = 0
        for request, owner, units, status in db.execute(
                "SELECT request, owner, units, status FROM issue WHERE generation=?", (generation,)):
            if (not all(type(s) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", s)
                        for s in (request, owner)) or type(units) is not int or not 1 <= units <= 1000000):
                raise Hold("invalid ledger row")
            if fields.pop("request:" + request, None) != f"{owner}:{units}":
                raise Hold("receipt mismatch")
            if status == "issued":
                issued += units
            elif status == "void":
                voided += units
            else:
                raise Hold("unresolved reservation")
    if fields or issued + voided + left != header[0]:
        raise Hold("unbalanced generation")
    return left + voided
