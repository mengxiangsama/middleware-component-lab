"""Run against isolated local files. The expected list is independent of the CSV."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from manifest import initialize, publish, stage
from verify import FAULTY, FIXED, HEADER, equal, totals_only

OLD = [("001", 1, "E")]
MANIFEST = [("000042", 3, "E"), ("000043", 4, "E"), ("42", 2, "W"), ("000099", 2, "E")]


def snapshot(database):
    with duckdb.connect(str(database)) as db:
        return db.execute("SELECT * FROM current_shipments ORDER BY tracking").fetchall()


def check(root):
    database = root / "report.duckdb"
    path = root / "shipment.csv"
    initialize(database)
    path.write_text(HEADER + "001,1,E\n", encoding="utf-8")
    equal(publish(database, path, 1, OLD), "new")
    prior = [(1, "001", 1, "E")]
    equal(snapshot(database), prior)

    def reject(reason, revision=2, manifest=MANIFEST, keep=prior):
        try:
            publish(database, path, revision, manifest)
        except ValueError as exc:
            equal(str(exc), reason)
        else:
            raise AssertionError("accepted: " + reason)
        equal(snapshot(database), keep)

    changes = [
        ("substitution", FIXED.replace("000043", "000044"), 1),
        ("warehouses", FIXED.replace("42,2,W", "42,2,E").replace("000099,2,E", "000099,2,W"), 2),
        ("quantities", FIXED.replace("000042,3,E", "000042,4,E").replace("000043,4,E", "000043,3,E"), 2),
    ]
    for name, content, count in changes:
        path.write_text(content, encoding="utf-8")
        equal(totals_only(path, (1, 1)), ((4, 11), (0, 0, 4, 11)))
        reject(f"staged: missing={count} extra={count}")
        print(f"PASS {name}: totals accepted 4/11, missing={count} extra={count}, kept v1")

    for content, reason in [
        (FIXED.replace("000099,2,E", "42,2,W"), "staged: missing=1 extra=1"),
        (FIXED.replace("42,2,W", "42,2,"), "staged: missing=1 extra=1"),
        (FIXED.replace("42,2,W", "42,2.0,W"), "staged: missing=1 extra=1"),
        (FAULTY, "staged: missing=2 extra=2"),
        (HEADER, "staged: missing=4 extra=0"),
        (FIXED.replace("42,2,W", "42,2147483648,W"), "staged: missing=1 extra=1"),
        (FIXED.replace("42,2,W", "42,2,W,extra"), "CSV parse error"),
        (FIXED.replace("tracking,units", "units,tracking"), "unexpected CSV header"),
        (FIXED.removesuffix("000099,2,E\n"), "staged: missing=1 extra=0"),
    ]:
        path.write_text(content, encoding="utf-8")
        reject(reason)
    print("PASS duplicates, empty warehouse, malformed units, wrong width/header and missing row kept v1")

    path.write_text(FIXED, encoding="utf-8")
    reject("empty manifest", manifest=[])
    reject("invalid manifest", manifest=[(42, 2, "W")])
    reject("invalid revision", revision=True)
    try:
        publish(database, path, 2, MANIFEST + [MANIFEST[0]])
    except duckdb.ConstraintException:
        pass
    else:
        raise AssertionError("duplicate manifest key")
    equal(snapshot(database), prior)
    with duckdb.connect(str(database)) as writer:
        writer.begin()
        equal(stage(writer, path, 2, MANIFEST), "new")
        equal(writer.execute("SELECT count(*) FROM current_shipments").fetchone(), (4,))
        equal(snapshot(database), prior)
        writer.rollback()
    equal(snapshot(database), prior)
    print("PASS invalid manifests refused, writer saw v2, reader kept v1 during and after rollback")

    equal(publish(database, path, 2, MANIFEST), "new")
    current = sorted((2, *line) for line in MANIFEST)
    equal(snapshot(database), current)
    path.write_text(HEADER + "".join(reversed(FIXED.splitlines(keepends=True)[1:])), encoding="utf-8")
    equal(publish(database, path, 2, MANIFEST), "replay")
    equal(snapshot(database), current)
    path.write_text(HEADER + "001,1,E\n", encoding="utf-8")
    reject("current_shipments: missing=1 extra=4", manifest=OLD, keep=current)
    reject("stale revision", revision=1, manifest=OLD, keep=current)
    with duckdb.connect(str(database)) as db:
        equal(db.execute("SELECT revision,count(*),sum(units) FROM shipments GROUP BY 1 ORDER BY 1").fetchall(),
              [(1, 1, 1), (2, 4, 11)])
    print("PASS v2=4/11, 000042 != 42, reordered replay, changed v2 and late v1 refused")


if __name__ == "__main__":
    print("duckdb=" + duckdb.__version__)
    with TemporaryDirectory(prefix="shipment-manifest-") as tmp:
        check(Path(tmp))
