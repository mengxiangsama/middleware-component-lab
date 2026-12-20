"""Use a dedicated MySQL instance to verify restore/import completeness."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")
    print(f"{label}: {actual!r}")


def check_fk_error(fn):
    try:
        fn()
    except pymysql.err.IntegrityError as error:
        equal("new orphan refused by enabled FK", error.args[0], 1452)
    else:
        raise AssertionError("foreign key should reject")


def import_batch(db):
    if execute(db, "SELECT @@SESSION.foreign_key_checks") != ((1,),):
        raise RuntimeError("use a dedicated writer with checks enabled")
    db.begin()
    try:
        missing = execute(db, (HERE / "orphans.sql").read_text())
        if missing:
            db.rollback()
            return missing
        execute(db, "INSERT INTO package SELECT id,account,tracking FROM staged_package")
        db.commit()
        return ()
    except BaseException:
        db.rollback()
        raise


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not the pinned isolated MySQL")
        execute(db, "CREATE DATABASE package_lab")
        execute(db, "USE package_lab")
        for statement in (HERE / "schema.sql").read_text().split(";"):
            if statement.strip():
                execute(db, statement)
        execute(db, "INSERT INTO shipment VALUES (1,'0007'),(1,'0008')")
        execute(db, "INSERT INTO package VALUES (1,1,'0007')")
        cfg = dict(config, database="package_lab")
        # Negative fixture uses its own connection and a non-published test table.
        with closing(pymysql.connect(**cfg)) as unsafe:
            execute(unsafe, "SET SESSION foreign_key_checks=0")
            try:
                execute(unsafe, "INSERT INTO restore_demo VALUES (7,2,'0007')")
            finally:
                execute(unsafe, "SET SESSION foreign_key_checks=1")
            equal("checks on, old wrong-account package still present",
                  execute(unsafe, """SELECT p.id,p.account,p.tracking FROM restore_demo p
                    LEFT JOIN shipment s ON s.account=p.account AND s.tracking=p.tracking
                    WHERE s.account IS NULL"""), ((7,2,"0007"),))
            check_fk_error(lambda: execute(unsafe, "INSERT INTO restore_demo VALUES (8,2,'0007')"))
        execute(db, "INSERT INTO staged_package VALUES (2,1,'0008'),(7,2,'0007')")
        with closing(pymysql.connect(**cfg)) as reader:
            equal("tracking alone masks missing account", execute(db, """
                SELECT p.id FROM staged_package p LEFT JOIN shipment s
                  ON s.tracking=p.tracking WHERE s.tracking IS NULL
                """), ())
            equal("composite source key detects orphan", import_batch(db), ((7,2,"0007"),))
            equal("rejected batch leaves even its good row unpublished",
                  execute(reader, "SELECT * FROM package ORDER BY id"), ((1,1,"0007"),))
            execute(db, "INSERT INTO shipment VALUES (2,'0007')")
            equal("verified source complete", import_batch(db), ())
            equal("published rows reference their own account",
                  execute(reader, "SELECT * FROM package ORDER BY id"),
                  ((1,1,"0007"),(2,1,"0008"),(7,2,"0007")))
        print(f"MySQL {version}")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
