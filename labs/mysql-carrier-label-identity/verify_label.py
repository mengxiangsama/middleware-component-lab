"""Synthetic carrier receipt attribution against real MySQL/InnoDB."""
import signal
import sys
from contextlib import closing
from pathlib import Path

import pymysql
from verify import interrupt, main


def sign(conn, carrier, acct, event_id, label_ref, tracking):
    """Input identity is expected to be authenticated and canonicalized upstream."""
    for value in (carrier, acct, event_id, tracking):
        if not isinstance(value, bytes) or not value:
            raise ValueError("nonempty byte identities required")
    if label_ref is not None and (not isinstance(label_ref, bytes) or not label_ref):
        raise ValueError("invalid original label reference")
    key = (carrier, acct, event_id)
    conn.begin()
    try:
        with conn.cursor() as c:
            c.execute("INSERT INTO receipt VALUES (%s,%s,%s,%s,%s,NULL,NULL) "
                      "ON DUPLICATE KEY UPDATE event_id=event_id",
                      (*key, label_ref, tracking))
            c.execute("SELECT label_ref,tracking,outcome,parcel_id FROM receipt "
                      "WHERE carrier=%s AND acct=%s AND event_id=%s FOR UPDATE", key)
            old_ref, old_tracking, status, parcel = c.fetchone()
            if (old_ref, old_tracking) != (label_ref, tracking):
                conn.rollback()
                return "conflict", None
            if status:
                conn.commit()
                return status, parcel

            matched = None
            if label_ref is not None:
                c.execute("SELECT parcel_id,tracking FROM label_issue "
                          "WHERE carrier=%s AND acct=%s AND label_ref=%s FOR SHARE",
                          (carrier, acct, label_ref))
                found = c.fetchone()
                if found and found[1] == tracking:
                    matched = found[0]

            status = "needs_review"
            if matched is not None:
                c.execute("UPDATE parcel SET signed=TRUE WHERE id=%s AND signed=FALSE", (matched,))
                status = "matched"
            c.execute("UPDATE receipt SET outcome=%s,parcel_id=%s "
                      "WHERE carrier=%s AND acct=%s AND event_id=%s",
                      (status, matched, *key))
            assert c.rowcount == 1
        conn.commit()
        return status, matched
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        def q(sql, args=None):
            cur.execute(sql, args)
            return cur.fetchall()

        assert q("SELECT VERSION(),@@default_storage_engine") == (("8.0.46","InnoDB"),)
        q("CREATE DATABASE label_lab")
        q("USE label_lab")
        for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if stmt.strip():
                q(stmt)
        original_lines = q("SELECT * FROM allocation ORDER BY parcel_id,line_id")

        # A common shortcut even scoped by carrier/account, still wrong if reused.
        assert q("SELECT parcel_id FROM label_issue WHERE carrier='C1' AND acct='A' "
                 "AND tracking='000123' ORDER BY parcel_id DESC LIMIT 1") == ((2,),)
        assert sign(db,b"C1",b"A",b"ambiguous",None,b"000123") == ("needs_review",None)
        assert sign(db,b"C1",b"A",b"bad-number",b"old",b"123") == ("needs_review",None)
        assert sign(db,b"C2",b"B",b"bad-scope",b"old",b"000123") == ("needs_review",None)
        # Even one candidate does not prove this delivery belongs to its issuance.
        assert sign(db,b"C1",b"A",b"short-no-ref",None,b"123") == ("needs_review",None)
        assert q("SELECT id FROM parcel WHERE signed") == ()
        print("Tracking-only shortcut selects P2; ambiguous, bad scope and mismatched literal leave all parcels untouched")

        assert sign(db,b"C1",b"A",b"E1",b"old",b"000123") == ("matched",1)
        assert sign(db,b"C1",b"A",b"E1",b"old",b"000123") == ("matched",1)
        assert sign(db,b"C1",b"A",b"E1",b"new",b"000123") == ("conflict",None)
        assert q("SELECT id FROM parcel WHERE signed") == ((1,),)
        assert q("SELECT count(*) FROM receipt WHERE carrier='C1' AND acct='A' "
                 "AND event_id='E1'") == ((1,),)
        print("Trusted old reference signs P1 only; replay returns P1, conflicting same event cannot sign P2")

        assert sign(db,b"C2",b"A",b"E1",b"old",b"000123") == ("matched",3)
        assert sign(db,b"C1",b"B",b"E1",b"old",b"000123") == ("matched",4)
        assert sign(db,b"C1",b"A",b"short-literal",b"short",b"123") == ("matched",5)
        assert q("SELECT id FROM parcel WHERE signed ORDER BY id") == ((1,),(3,),(4,),(5,))
        assert q("SELECT * FROM allocation ORDER BY parcel_id,line_id") == original_lines
        assert q("SELECT count(*) FROM receipt WHERE outcome='needs_review'") == ((4,),)
        print("Carrier/account isolation keeps P3/P4 separate; 123 signs P5 only; all six allocations unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
