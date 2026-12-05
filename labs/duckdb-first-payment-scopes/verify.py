from datetime import date
from pathlib import Path

import duckdb

with duckdb.connect() as db:
    db.execute("SET TimeZone='UTC'")
    db.execute("CREATE TABLE members(member_id VARCHAR PRIMARY KEY, signup_day DATE, source VARCHAR)")
    db.executemany("INSERT INTO members VALUES (?,?,?)", [
        ("A","2026-11-11","organic"), ("B","2026-11-12","paid"),
        ("C","2026-12-01","organic"), ("D","2026-12-01","organic"),
    ])
    db.execute("""CREATE TABLE pay_event(
        event_id VARCHAR PRIMARY KEY, member_id VARCHAR, product VARCHAR,
        paid_at TIMESTAMPTZ, status VARCHAR)""")
    db.executemany("INSERT INTO pay_event VALUES (?,?,?,CAST(? AS TIMESTAMPTZ),?)", [
        ("A0","A","draw","2026-11-30 23:54:00+08:00","PAID"),
        ("A1","A","draw","2026-12-01 00:02:00+08:00","PAID"),
        ("A2","A","mall","2026-12-01 10:20:00+08:00","PAID"),
        ("B1","B","mall","2026-12-01 12:30:00+08:00","PAID"),
        ("C1","C","draw","2026-12-01 13:35:00+08:00","PAID"),
        ("D1","D","mall","2026-12-01 15:22:00+08:00","PENDING"),
        ("B2","B","draw","2026-12-02 10:00:00+08:00","PAID"),
        ("C2","C","mall","2026-12-02 11:00:00+08:00","PAID"),
    ])
    sql=Path(__file__).with_name("report.sql").read_text(encoding="utf-8")
    dates=["2026-12-01","2026-12-03"]
    good=db.execute(sql,dates).fetchall()
    assert good==[(date(2026,12,1),3,2,1,2,1),(date(2026,12,2),2,0,1,1,0)],good
    clipped=sql.replace("FROM pay_event WHERE status='PAID'",
                        "FROM pay_event WHERE status='PAID' AND timezone('Asia/Shanghai', paid_at)::DATE >= DATE '2026-12-01'")
    wrong=db.execute(clipped,dates).fetchall()
    assert wrong[0]==(date(2026,12,1),3,3,2,2,1),wrong
    print("Dec 1: paying=3, first overall=2, first draw=1, first mall=2, signup day=1")
    print("Dec 2: two product-first payers, zero first-ever payers; clipping history incorrectly adds A on Dec 1")
