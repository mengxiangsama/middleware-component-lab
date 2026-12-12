"""Monthly invitee status and count, separate from the immutable gross-spend ranking."""
from contextlib import closing
from pathlib import Path

import pymysql

SQL = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
STATES = (None, "SPENT", "UNSPENT", "PENDING")


def monthly_list(cfg, inviter, month, bounds, status=None, *, size=50, offset=0):
    if status not in STATES or not 1 <= size <= 50 or offset < 0:
        raise ValueError("invalid invitee list request")
    start, stop = bounds(month)
    # Resolve inviter from authenticated scope and month on the server.
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute(SQL, dict(inviter=inviter, month=month, start=start, stop=stop,
                              status=status, size=size, offset=offset))
        rows = cur.fetchall()
    total, ready = rows[0][:2]
    return total, bool(ready), [
        (invitee, int(spent), int(credit), state)
        for _, _, invitee, spent, credit, state in rows if invitee is not None
    ]


def check_consumption(cfg, month, bounds):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.executemany("INSERT INTO invitation VALUES (3,%s)", [(n,) for n in range(21, 27)])
        cur.executemany("INSERT INTO paid_event VALUES (%s,%s,%s,%s,%s,%s,%s)", [
            ("MALL", 31, 3, 21, "2026-11-30 16:00:00", 99, 0),
            ("BOX", 31, 3, 22, "2026-12-04", 200, 2),
            ("MALL", 32, 3, 22, "2026-12-05", 100, 1),
            ("MALL", 33, 3, 23, "2026-12-05", 0, 0),
            ("MALL", 34, 3, 24, "2026-12-31 16:00:00", 300, 3),
            ("BOX", 35, 3, 25, "2026-11-30 15:59:59.999999", 300, 3),
            ("BOX", 36, 3, 26, "2026-12-04", 90, 0),
        ])
        cur.execute("INSERT INTO monthly_source_ready VALUES (3,%s,'MALL')", (month,))
        cur.execute("INSERT INTO monthly_source_ready VALUES (2,%s,'BOX')", (month,))

    def report(status=None, **kw):
        return monthly_list(cfg, 3, month, bounds, status, **kw)

    assert report() == (6, False, [
        (22,300,3,"SPENT"), (26,90,0,"SPENT"), (25,0,0,"PENDING"),
        (24,0,0,"PENDING"), (23,0,0,"PENDING"), (21,99,0,"SPENT"),
    ])
    assert report("SPENT", size=2) == (3, False, [(22,300,3,"SPENT"), (26,90,0,"SPENT")])
    assert report("SPENT", size=2, offset=2) == (3, False, [(21,99,0,"SPENT")])
    assert report("SPENT", offset=50) == (3, False, [])
    assert report("UNSPENT") == (0, False, [])
    assert report("PENDING") == (3, False, [(25,0,0,"PENDING"), (24,0,0,"PENDING"),
                                            (23,0,0,"PENDING")])
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("INSERT INTO monthly_source_ready VALUES (3,%s,'BOX')", (month,))
    assert report("UNSPENT") == (3, True, [(25,0,0,"UNSPENT"), (24,0,0,"UNSPENT"),
                                           (23,0,0,"UNSPENT")])
    assert report("PENDING") == (0, True, [])
    assert len(report()[2]) == 6 and monthly_list(cfg, 99, month, bounds) == (0, False, [])
    print("monthly list: 99 cents spent / 0 credit is SPENT; 2 sources sum 300 / 3 once")
    print("monthly list: incomplete source 3 pending / 0 unspent; complete 0 pending / 3 unspent")
    print("monthly list: filtered total=3 over two pages and empty offset, stable ties, month and inviter isolated")
