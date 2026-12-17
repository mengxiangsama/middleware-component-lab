"""Readonly candidate calculation over a sealed round; does not select winners."""
from contextlib import closing, contextmanager
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


@contextmanager
def tx(cfg):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        db.begin()
        try:
            yield cur
            db.commit()
        except BaseException:
            db.rollback()
            raise


def sql(cur, query, args=()):
    cur.execute(query, args)
    return cur.fetchall()


def round_lock(cur, round_id):
    row = sql(cur, "SELECT final_seq FROM draw_round WHERE round_id=%s FOR UPDATE", (round_id,))
    if not row:
        raise ValueError("unknown round")
    return row[0][0]


def record(cfg, round_id, seq, event, member):
    with tx(cfg) as cur:
        final = round_lock(cur, round_id)
        found = sql(cur, """SELECT draw_seq,event_id,member_id FROM draw_event
            WHERE round_id=%s AND (event_id=%s OR draw_seq=%s) FOR UPDATE""", (round_id, event, seq))
        if found:
            return "replay" if found == ((seq, event, member),) else "conflict"
        if final is not None:
            return "sealed"
        cur.execute("INSERT INTO draw_event VALUES (%s,%s,%s,%s)", (round_id, seq, event, member))
        return "recorded"


def seal(cfg, round_id, from_source, *, cancelled):
    """The trusted close notice must supply both the raw boundary and the full exclusion list."""
    with tx(cfg) as cur:
        return seal_in_tx(cur, round_id, from_source, cancelled=cancelled)


def seal_in_tx(cur, round_id, from_source, *, cancelled):
    # Call at the start of a fresh transaction. Every writer takes this same parent lock first.
    if type(from_source) is not int or not 0 <= from_source <= 2_147_483_647:
        raise ValueError("invalid final sequence")
    if not isinstance(cancelled, (tuple, list)):
        raise ValueError("explicit cancellation list required")
    requested = {}
    for seq, event, member in cancelled:
        if (type(seq) is not int or not 1 <= seq <= from_source or seq in requested
                or not isinstance(event, bytes) or not 1 <= len(event) <= 40
                or type(member) is not int):
            raise ValueError("invalid or duplicate cancellation")
        requested[seq] = (event, member)

    final = round_lock(cur, round_id)
    if final is not None:
        prior = sql(cur, """SELECT e.draw_seq,e.event_id,e.member_id
            FROM draw_cancelled c JOIN draw_event e USING (round_id,draw_seq)
            WHERE c.round_id=%s""", (round_id,))
        same = {seq: (event, member) for seq, event, member in prior} == requested
        return "replay" if final == from_source and same else "conflict"

    # A cancelled event must still be present. Positive, unique raw positions must cover 1..final.
    count, high = sql(cur, """SELECT COUNT(*), COALESCE(MAX(draw_seq),0)
                              FROM draw_event WHERE round_id=%s""", (round_id,))[0]
    if (count, high) != (from_source, from_source):
        return "incomplete"
    if requested:
        stored = sql(cur, """SELECT draw_seq,event_id,member_id FROM draw_event
            WHERE round_id=%s AND draw_seq IN %s""", (round_id, tuple(requested)))
        if {seq: (event, member) for seq, event, member in stored} != requested:
            return "conflict"
        cur.executemany("INSERT INTO draw_cancelled (round_id,draw_seq) VALUES (%s,%s)",
                        [(round_id, seq) for seq in sorted(requested)])
    cur.execute("UPDATE draw_round SET final_seq=%s WHERE round_id=%s", (from_source, round_id))
    return "sealed"


def candidates(cfg, round_id, edge, n):
    if edge not in ("first", "last") or type(n) is not int or not 1 <= n <= 500:
        raise ValueError("invalid window")
    direction = "ASC" if edge == "first" else "DESC"
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        # Same statement and read view for seal presence, window, and grouping.
        result = sql(cur, f"""WITH sealed AS (
            SELECT round_id, final_seq FROM draw_round WHERE round_id=%s AND final_seq IS NOT NULL
        ), windowed AS (
            SELECT d.draw_seq,d.member_id FROM draw_event d JOIN sealed s USING (round_id)
            WHERE d.draw_seq <= s.final_seq
              AND NOT EXISTS (SELECT 1 FROM draw_cancelled c
                              WHERE c.round_id=d.round_id AND c.draw_seq=d.draw_seq)
            ORDER BY d.draw_seq {direction} LIMIT %s
        ), people AS (
            SELECT member_id, COUNT(*) AS audit_draws, MIN(draw_seq) AS lo, MAX(draw_seq) AS hi
            FROM windowed GROUP BY member_id
        )
        SELECT s.final_seq,p.member_id,p.audit_draws,p.lo,p.hi
        FROM sealed s LEFT JOIN people p ON TRUE ORDER BY p.member_id""", (round_id, n))
    if not result:
        return None
    # One row per member; audit_draws is evidence, NEVER a selection weight.
    return tuple(r[1:] for r in result if r[1] is not None)


def run(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        assert sql(cur, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(cur, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        cur.execute("CREATE DATABASE candidate_fixture")
        cur.execute("USE candidate_fixture")
        for item in (LAB / "schema.sql").read_text().split(";"):
            if item.strip():
                cur.execute(item)
        cur.execute("INSERT INTO draw_round VALUES (1,NULL),(2,NULL),(3,NULL)")
    cfg = dict(cfg, database="candidate_fixture")
    # Business order is D,A,A,A,B; transport delivery order differs.
    for seq, event, member in ((5,b"E5",20),(1,b"E1",40),(2,b"E2",10),(4,b"E4",10)):
        assert record(cfg, 1, seq, event, member) == "recorded"
    assert record(cfg, 1, 5, b"E5", 20) == "replay"
    assert record(cfg, 1, 5, b"E5", 40) == "conflict"
    assert record(cfg, 1, 5, b"other", 20) == "conflict"
    assert seal(cfg, 1, 5, cancelled=()) == "incomplete" and candidates(cfg, 1, "last", 4) is None
    assert record(cfg, 1, 3, b"E3", 10) == "recorded"
    assert seal(cfg, 1, 5, cancelled=()) == "sealed"
    assert record(cfg, 1, 6, b"E6", 30) == "sealed"
    assert record(cfg, 1, 5, b"E5", 20) == "replay"
    assert seal(cfg, 1, 5, cancelled=()) == "replay" and seal(cfg, 1, 6, cancelled=()) == "conflict"
    assert candidates(cfg, 1, "last", 4) == ((10,3,2,4),(20,1,5,5))
    assert candidates(cfg, 1, "first", 4) == ((10,3,2,4),(40,1,1,1))
    assert candidates(cfg, 1, "last", 1) == ((20,1,5,5),)
    assert candidates(cfg, 1, "first", 10) == ((10,3,2,4),(20,1,5,5),(40,1,1,1))
    assert record(cfg, 2, 1, b"E5", 30) == "recorded" and seal(cfg, 2, 1, cancelled=()) == "sealed"
    assert candidates(cfg, 2, "last", 4) == ((30,1,1,1),)
    assert seal(cfg, 3, 0, cancelled=()) == "sealed" and candidates(cfg, 3, "last", 4) == ()
    print("last 4 events: A,A,A,B; candidates A/B once each; first 4 candidates A/D")
    print("replay stable; collision rejected; missing seq 3 blocks seal, late seq 6 does not rewrite it")
    print("different round isolated; empty sealed and unsealed distinguished; no winners selected")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
