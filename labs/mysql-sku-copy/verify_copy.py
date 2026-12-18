"""Node plans exact identifier arithmetic; MySQL applies an all-or-nothing copy."""
from contextlib import closing
import json
from pathlib import Path
import signal
import subprocess
import sys

import pymysql
from verify import main, interrupt, execute as sql, tx

HERE = Path(__file__).resolve().parent
A, B = 2000000000000000001, 2000000000000000257  # Synthetic identifiers.


def plan(ids):
    run = subprocess.run(["node", str(HERE / "plan.mjs")], input=json.dumps(ids), text=True,
                         capture_output=True, timeout=6)
    if run.returncode:
        raise ValueError(run.stderr)
    return json.loads(run.stdout)


def candidates(db, tenant, barcode):
    return sql(db, "SELECT sku_id FROM sku WHERE tenant_id=%s AND barcode=%s ORDER BY sku_id",
               (tenant, barcode))


def insert_target(cur, tenant, move, barcode, price):
    # No upsert: an occupied destination fails the entire batch.
    cur.execute("""INSERT INTO sku (tenant_id,sku_id,spu_id,barcode,mall_cent,gift_cent,offer_type)
                   VALUES (%s,%s,NULL,%s,%s,%s,1)""",
                (tenant, int(move["to"]), barcode, price, price))


def apply(db, tenant, operation, ids):
    moves = sorted(plan(ids), key=lambda row: int(row["from"]))
    encoded = json.dumps(moves)
    with tx(db), db.cursor() as cur:
        try:
            cur.execute("INSERT INTO copy_receipt (tenant_id,operation_id,plan) VALUES (%s,%s,%s)",
                        (tenant, operation, encoded))
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            cur.execute("""SELECT plan FROM copy_receipt
                           WHERE tenant_id=%s AND operation_id=%s FOR UPDATE""", (tenant, operation))
            return "REPLAY" if json.loads(cur.fetchone()[0]) == moves else "CONFLICT"
        for move in moves:
            # Bind exact strings as checked integers rather than SQL comparing a BIGINT to a string.
            cur.execute("""SELECT barcode,mall_cent FROM sku
                           WHERE tenant_id=%s AND sku_id=%s FOR UPDATE""", (tenant, int(move["from"])))
            source = cur.fetchone()
            if source is None:
                raise ValueError("source missing in this tenant")
            barcode, price = source
            insert_target(cur, tenant, move, barcode, price)
    return "COPIED"


def expect_error(call, kind, check):
    try:
        call()
    except kind as error:
        assert check(error), error
    else:
        raise AssertionError("expected rejection")


def exercise(cfg, _data):
    ids = [str(A), str(B)]
    subprocess.run(["node", "-e", """
        for (const raw of process.argv.slice(1)) {
            const n = Number(raw);
            if (!(n + 10 === n && BigInt(n) !== BigInt(raw) + 10n))
                throw new Error('negative control did not lose +10');
        }
    """, *ids], check=True, timeout=6)
    assert plan(ids) == [{"from": str(n), "to": str(n + 10)} for n in (A, B)]
    for bad, message in (([A], "decimal ID strings"), ([str(A),str(A)], "decimal ID strings"),
                         ([str(9223372036854775798)], "signed BIGINT"),
                         ([str(A),str(A+10)], "another selected source")):
        expect_error(lambda: plan(bad), ValueError, lambda e: message in str(e))
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE copy_fixture")
        sql(db, "USE copy_fixture")
        for ddl in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(db, ddl)
        for tenant, sku, spu, barcode in (
            (1,A,101,b"sample-001"), (1,B,102,b"sample-001"), (1,B+10,103,b"occupied"),
            (2,A+10,104,b"sample-001"),
        ):
            sql(db, "INSERT INTO sku VALUES (%s,%s,%s,%s,7500,1000,2)", (tenant, sku, spu, barcode))
        assert candidates(db, 1, b"sample-001") == ((A,), (B,))
        expect_error(lambda: apply(db, 1, b"copy", ids), pymysql.err.IntegrityError,
                     lambda e: e.args[0] == 1062)
        assert sql(db, "SELECT sku_id FROM sku WHERE tenant_id=1 AND sku_id=%s", (A+10,)) == ()
        assert sql(db, "SELECT COUNT(*) FROM copy_receipt") == ((0,),)
        assert sql(db, "SELECT spu_id FROM sku WHERE tenant_id=1 AND sku_id=%s", (B+10,)) == ((103,),)
        sql(db, "DELETE FROM sku WHERE tenant_id=1 AND sku_id=%s", (B+10,))
        assert apply(db, 1, b"copy", ids) == "COPIED"
        assert apply(db, 1, b"copy", list(reversed(ids))) == "REPLAY"
        assert apply(db, 1, b"copy", [str(A)]) == "CONFLICT"
        assert sql(db, """SELECT CAST(sku_id AS CHAR),spu_id,mall_cent,gift_cent,offer_type
                          FROM sku WHERE tenant_id=1 AND sku_id IN (%s,%s) ORDER BY sku_id""",
                   (A+10, B+10)) == tuple((str(n+10),None,7500,7500,1) for n in (A,B))
        assert sql(db, "SELECT spu_id FROM sku WHERE tenant_id=2 AND sku_id=%s", (A+10,)) == ((104,),)
        assert sql(db, "SELECT COUNT(*) FROM sku") == ((5,),)
    print("two barcode candidates kept distinct; exact +10 IDs round-trip; occupied destination "
          "rolled back earlier copy and receipt; valid batch wrote two, replay zero, other tenant unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
