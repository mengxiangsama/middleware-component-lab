"""Verify an explicit keep / withdraw / set contract against real MySQL."""
from contextlib import closing
import json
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


def strict_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def patch(db, sku, version, body):
    obj = json.loads(body, object_pairs_hook=strict_object)
    if not isinstance(obj, dict) or not obj or set(obj) - {"note", "price_cents"}:
        raise ValueError("unsupported patch")
    if "note" in obj and (type(obj["note"]) is not str or len(obj["note"]) > 80):
        raise ValueError("invalid note")
    present, json_type, text = execute(db, (HERE / "decode.sql").read_text(), (body,))[0]
    if not present:
        action, cents = "KEEP", None
    elif json_type == "NULL":
        action, cents = "WITHDRAW", None
    elif json_type == "INTEGER" and 0 <= int(text) <= 100_000_000:
        action, cents = "SET", int(text)
    else:
        raise ValueError("invalid integer cents")
    db.begin()
    try:
        rows = execute(db, "SELECT version,price_cents,note FROM listing WHERE sku=%s FOR UPDATE", (sku,))
        if not rows or rows[0][0] != version:
            db.rollback()
            return "CONFLICT"
        _, current, note = rows[0]
        execute(db, "UPDATE listing SET version=version+1,price_cents=%s,note=%s WHERE sku=%s",
                (current if action == "KEEP" else cents, obj.get("note", note), sku))
        db.commit()
        return action
    except BaseException:
        db.rollback()
        raise


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not the pinned isolated MySQL")
        execute(db, "CREATE DATABASE edit_lab")
        execute(db, "USE edit_lab")
        execute(db, """CREATE TABLE listing(
            sku INT PRIMARY KEY, version INT NOT NULL, price_cents BIGINT NULL,
            note VARCHAR(80) NOT NULL, CHECK (price_cents >= 0)
        ) ENGINE=InnoDB""")
        execute(db, "INSERT INTO listing VALUES (7,1,1299,'old')")
        with closing(pymysql.connect(**dict(config, database="edit_lab"))) as obs:
            snap = lambda: execute(obs, "SELECT version,price_cents,note FROM listing")[0]
            bad = "SELECT JSON_VALUE(%s, '$.price_cents' RETURNING SIGNED)"
            equal("bad decoder conflates missing and explicit null",
                  [execute(db, bad, (body,))[0][0]
                   for body in ('{"note":"new"}','{"price_cents":null}')], [None, None])
            equal("note only keeps price", patch(db, 7, 1, '{"note":"new"}'), "KEEP")
            equal("note completed, price 1299 retained", snap(), (2,1299,"new"))
            equal("explicit withdrawal", patch(db, 7, 2, '{"price_cents":null}'), "WITHDRAW")
            equal("withdrawn is SQL NULL", snap(), (3,None,"new"))
            equal("zero is an actual price", patch(db, 7, 3, '{"price_cents":0}'), "SET")
            equal("committed zero is not missing", snap(), (4,0,"new"))
            equal("stale withdrawal conflict", patch(db, 7, 2, '{"price_cents":null}'), "CONFLICT")
            for body in ('{"price_cents":"0"}','{"price_cents":0.5}','{"price_cents":-1}',
                         '{"price_cents":0,"price_cents":null}'):
                try:
                    patch(db, 7, 4, body)
                except ValueError:
                    pass
                else:
                    raise AssertionError("bad amount accepted")
            equal("stale and malformed edits leave current price and version", snap(), (4,0,"new"))
        print(f"MySQL {version}")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
