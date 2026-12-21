"""Real DuckDB files, synthetic CSV and preverified closure inputs, one publisher."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import duckdb

from manifest import ZeroConfirmation, initialize, publish, stage
from verify import FIXED, HEADER, equal
from verify_manifest import MANIFEST, OLD, snapshot

STREAM = "carrier-a.daily"
ZERO = ZeroConfirmation(STREAM, 2, "close-2", "SEALED", 0, 0)
FIRST = HEADER + "001,1,E\n"
V1 = (1, None, 1, 1)
V2 = (2, "close-2", 0, 0)
REPORT = "SELECT revision, zero_approval, tickets, units FROM current_report"


def report(database):
    with duckdb.connect(str(database)) as db:
        return db.execute(REPORT).fetchone()


def interrupt(database, path, commit):
    # Parent closes all connections before starting the only writer. Simulate
    # loss of the publisher, including the reply, without graceful DB shutdown.
    program = """
import os, sys, duckdb
from manifest import stage
from verify_zero import ZERO
db = duckdb.connect(sys.argv[1])
db.begin()
if stage(db, sys.argv[2], 2, [], zero=ZERO) != "new":
    raise RuntimeError("unexpected replay")
if sys.argv[3] == "commit":
    db.commit()
    os._exit(74)
os._exit(73)
"""
    args = [sys.executable, "-B"] + (["-O"] if sys.flags.optimize else [])
    result = subprocess.run([*args, "-c", program, str(database), str(path),
                             "commit" if commit else "abort"],
                            cwd=Path(__file__).resolve().parent, timeout=20)
    equal(result.returncode, 74 if commit else 73)


def check(root):
    database = root / "report.duckdb"
    path = root / "shipment.csv"
    initialize(database, stream=STREAM)
    equal(report(database), None)
    equal(snapshot(database), [])
    path.write_bytes(FIRST.encode())
    equal(publish(database, path, 1, OLD), "new")
    equal(report(database), V1)

    def reject(reason, *, body=HEADER, zero=ZERO, revision=2, rows=(), keep=V1):
        path.write_bytes(body.encode())
        try:
            publish(database, path, revision, rows, zero=zero)
        except ValueError as exc:
            equal(str(exc), reason)
        else:
            raise AssertionError("accepted: " + reason)
        equal(report(database), keep)

    reject("empty manifest", zero=None)
    for changes in (dict(stream="carrier-b.daily"), dict(revision=3), dict(approval=" "),
                    dict(status="OPEN"), dict(tickets=1), dict(units=2), dict(tickets=False)):
        reject("invalid zero confirmation", zero=replace(ZERO, **changes))
    reject("nonempty manifest with zero confirmation", body=FIRST, rows=OLD)
    for content in ("", "units,tracking,warehouse\n", FIRST, HEADER + "bad,row\n",
                    HEADER + "\n", HEADER + "001,x,E\n", HEADER.rstrip(),
                    HEADER.replace("\n", "\r\n") + "x"):
        reject("expected header-only CSV", body=content)
    equal(snapshot(database), [(1, "001", 1, "E")])
    print("PASS missing/wrong closure, nonzero plan, empty file, extra bytes or bad rows kept v1=1/1")

    path.write_bytes(HEADER.encode())
    with duckdb.connect(str(database)) as writer:
        writer.begin()
        equal(stage(writer, path, 2, [], zero=ZERO), "new")
        equal(writer.execute(REPORT).fetchone(), V2)
        equal(report(database), V1)
        writer.rollback()
    equal(report(database), V1)
    interrupt(database, path, commit=False)
    equal(report(database), V1)
    interrupt(database, path, commit=True)
    equal(report(database), V2)
    equal(snapshot(database), [])
    with duckdb.connect(str(database)) as db:
        detail_only = db.execute("""SELECT max(revision), count(*), sum(units)
            FROM shipments WHERE revision=(SELECT max(revision) FROM shipments)""").fetchone()
        equal(detail_only, (1, 1, 1))
    print("PASS reader/rollback/precommit exit kept v1; after commit exit: detail max v1=1/1, report v2=0/0")

    path.write_bytes(HEADER.replace("\n", "\r\n").encode())
    equal(publish(database, path, 2, [], zero=ZERO), "replay")
    reject("conflicting release", zero=replace(ZERO, approval="other"), keep=V2)
    reject("conflicting release", body=FIRST, zero=None, rows=OLD, keep=V2)
    reject("stale revision", body=FIRST, zero=None, rows=OLD, revision=1, keep=V2)
    path.write_bytes(HEADER.encode())
    try:
        publish(database, path, 3, [], zero=replace(ZERO, revision=3))
    except duckdb.ConstraintException:
        pass
    else:
        raise AssertionError("reused closure ID")
    equal(report(database), V2)
    print("PASS replay after lost reply, conflicting v2, late v1 and reused approval refused")

    path.write_bytes(FIXED.encode())
    equal(publish(database, path, 3, MANIFEST), "new")
    v3 = (3, None, 4, 11)
    equal(report(database), v3)
    reject("stale revision", keep=v3)
    reject("conflicting release", zero=replace(ZERO, revision=3, approval="close-3"),
           revision=3, keep=v3)
    equal(snapshot(database), sorted((3, *line) for line in MANIFEST))
    with duckdb.connect(str(database)) as db:
        equal(db.execute("SELECT * FROM releases ORDER BY revision").fetchall(),
              [(1, None), (2, "close-2"), (3, None)])
        equal(db.execute("SELECT revision, count(*) FROM shipments GROUP BY 1 ORDER BY 1").fetchall(),
              [(1, 1), (3, 4)])
    print("PASS v3=4/11, late zero refused, three receipts and five historical rows")

    # Same empty detail result, but no release vs. an explicitly closed first version.
    database = root / "first-zero.duckdb"
    initialize(database, stream=STREAM)
    equal(report(database), None)
    reject("invalid zero confirmation", zero=replace(ZERO, revision=True), revision=1, keep=None)
    equal(publish(database, path, 2, [], zero=ZERO), "new")
    equal(report(database), V2)
    equal(snapshot(database), [])
    database = root / "default.duckdb"
    initialize(database)
    reject("invalid zero confirmation", keep=None)
    print("PASS unpublished != zero on first release; default stream refuses zero")


if __name__ == "__main__":
    print("duckdb=" + duckdb.__version__)
    with TemporaryDirectory(prefix="shipment-zero-") as tmp:
        check(Path(tmp).resolve())
