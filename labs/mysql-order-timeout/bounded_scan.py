"""A small local fixed-delay scanner with bounded pages and failure isolation."""
import sched
import signal
import sys
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

import pymysql
from run_lab import HERE, SCAN, ReservationInconsistent, attempt_close, check, commit_attempt, read, state
from verify import interrupt, main


@dataclass
class Sweep:
    cutoff: int | None = None
    last: tuple[int, int] = (-1, 0)  # expires_at, order ID

    def tick(self, db, now, limit):
        if not 1 <= limit <= 1000:
            raise ValueError("invalid page budget")
        if self.cutoff is None:
            self.cutoff = now
        as_of = self.cutoff
        t, oid = self.last
        rows = read(db, SCAN, (as_of, t, t, oid, limit))
        result = Tick(as_of, [row[0] for row in rows])
        for order, expires in rows:
            try:
                if commit_attempt(db, attempt_close, order, as_of):
                    result.closed.append(order)
            except ReservationInconsistent:
                # Domain inconsistency (missing pre-reservation in this demo).
                # Log this order separately; a later sweeper should retry after repair.
                result.inconsistent.append(order)
            # Do not let one bad candidate block all candidates behind its cursor.
            self.last = (expires, order)
        result.sweep_finished = len(rows) < limit
        if result.sweep_finished:
            self.cutoff, self.last = None, (-1, 0)
        return result


@dataclass
class Tick:
    cutoff: int
    candidates: list[int] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)
    inconsistent: list[int] = field(default_factory=list)
    sweep_finished: bool = False


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        check(cur.fetchone() == (expected_version,"InnoDB"))
        cur.execute("CREATE DATABASE scan_lab")
        admin.select_db("scan_lab")
        for ddl in (HERE/"schema.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
    cfg=dict(config,database="scan_lab")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as obs, db.cursor() as cur:
        def fixture(oid, at, reservation_present=True):
            cur.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)",(oid,at))
            cur.execute("INSERT INTO sku_stock VALUES (%s,7)",(100+oid,))
            if reservation_present:
                cur.execute("INSERT INTO reservation(order_id,sku_id,quantity) VALUES(%s,%s,3)", (oid,100+oid))
        fixture(1,999,False)
        fixture(2,1000)
        fixture(3,1000)
        fixture(4,1001)

        worker=Sweep()
        scheduler=sched.scheduler(time.monotonic,time.sleep)
        reports, started=[],[]
        observed_time=1000
        small_delay=.055
        baseline=("PENDING",((0,7),))
        closed=("CLOSED",((1,10),))

        def scheduled_tick():
            nonlocal observed_time
            started.append(time.monotonic())
            report=worker.tick(db,observed_time,limit=2)
            reports.append(report)
            n=len(reports)
            if n==1:
                check(report==Tick(1000,[1,2],[2],[1],False), report)
                check(state(obs,1)==("PENDING",()) and state(obs,2)==closed)
                fixture(9,998)  # Arrives late with a key before the active cursor.
                observed_time=1001
            if n==2:
                check(report==Tick(1000,[3],[3],[],True), report)
                check(state(obs,4)==baseline and state(obs,9)==baseline)
            if n==3:
                check(report==Tick(1001,[9,1],[9],[1],False), report)
                cur.execute("INSERT INTO reservation(order_id,sku_id,quantity) VALUES(1,101,3)")
            if n==4:
                check(report==Tick(1001,[4],[4],[],True), report)
                check(state(obs,1)==baseline)
            if n==5:
                check(report==Tick(1001,[1],[1],[],True), report)
            if n==6:
                check(report==Tick(1001,[],[],[],True), report)
            if n<6:
                scheduler.enter(small_delay,1,scheduled_tick)

        scheduler.enter(0,1,scheduled_tick)
        scheduler.run()
        check(len(reports)==6 and all(y-x>=small_delay-.009 for x,y in zip(started,started[1:])))
        check(len({oid for r in reports for oid in r.closed})==5)
        check(all(state(obs,k)==closed for k in (1,2,3,4,9)))
        check(read(obs,SCAN,(1001,-1,-1,0,5))==())
        print("six real local fixed-delay ticks:", [(r.cutoff,r.candidates,r.closed,r.inconsistent) for r in reports])
        print("PASS: inconsistent order did not starve followers, late earlier key retried next sweep,"
              " future order not closed in prior sweep, repaired row closed once")


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]),exercise=run)
