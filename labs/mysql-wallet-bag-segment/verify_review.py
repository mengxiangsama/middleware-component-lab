"""Verify exact historical review and reopening against real MySQL transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys

import pymysql

from publish_pair import confirm_original, publish_next, receive, snapshot
from verify import execute, interrupt, main
from verify_publication import AbortPublication, wait_on_head


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as observer:
        execute(observer, "CREATE DATABASE paired_report_lab")
        observer.select_db("paired_report_lab")
        script = Path(__file__).with_name("publication.sql").read_text()
        text = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("--"))
        for ddl in filter(str.strip, text.split(";")):
            execute(observer, ddl)
        execute(observer, "INSERT INTO released_segment VALUES (1,0,4100,1000),(2,0,5200,0)")
        execute(observer, "INSERT INTO conversion_plan VALUES (1,1,'a',600),(1,2,'b',400)")
        config = dict(cfg,database="paired_report_lab")
        for ref, units in ((b"a",600),(b"b",400)):
            for side in ("WALLET","BAG"):
                assert receive(observer,1,ref,side,units)=="RECORDED"
        assert publish_next(observer,1)==("PUBLISHED",1)
        assert receive(observer,1,b"a","BAG",599)=="CONFLICT"
        assert snapshot(observer,1)==((1,4700,400,None),)
        assert confirm_original(observer,1,1,"BAG",598,600,b"review-1")=="NO_EXACT_DISPUTE"
        assert confirm_original(observer,1,1,"BAG",599,599,b"review-1")=="EVIDENCE_MISMATCH"

        def rollback():
            raise AbortPublication()

        try:
            confirm_original(observer,1,1,"BAG",599,600,b"review-1",before_commit=rollback)
        except AbortPublication:
            pass
        else:
            raise AssertionError("expected review rollback")
        assert snapshot(observer,1)==((1,4700,400,None),)
        assert execute(observer,"SELECT COUNT(*) FROM conversion_review")==((0,),)
        assert publish_next(observer,1)==("HISTORICAL_REVIEW",1)
        print("PASS incorrect evidence and simulated rollback leave 5100 unknown")

        with closing(pymysql.connect(**config)) as adjudicator, ThreadPoolExecutor(max_workers=1) as pool:
            started = Queue()
            owner = execute(adjudicator,"SELECT CONNECTION_ID()")[0][0]

            def new_variant():
                with closing(pymysql.connect(**config)) as sender:
                    started.put(execute(sender,"SELECT CONNECTION_ID()")[0][0])
                    return receive(sender,1,b"a","BAG",598)

            pending = []

            def overlap():
                pending.append(pool.submit(new_variant))
                wait_on_head(observer,started.get(timeout=5),owner,pending[0])
                assert snapshot(observer,1)==((1,4700,400,None),)

            assert confirm_original(adjudicator,1,1,"BAG",599,600,b"review-1",
                                    before_commit=overlap)=="CONFIRMED"
            assert pending[0].result(timeout=5)=="CONFLICT"

        assert snapshot(observer,1)==((1,4700,400,None),)
        assert snapshot(observer,2)==((0,5200,0,1),)
        assert confirm_original(observer,1,1,"BAG",599,600,b"review-1")=="REPLAY"
        assert confirm_original(observer,1,1,"BAG",598,600,b"review-1")=="REVIEW_REF_CONFLICT"
        assert publish_next(observer,1)==("HISTORICAL_REVIEW",1)
        assert confirm_original(observer,1,1,"BAG",598,600,b"review-2")=="CONFIRMED"
        assert snapshot(observer,1)==((1,4700,400,1),)
        assert publish_next(observer,1)==("PUBLISHED",2)
        assert receive(observer,1,b"a","BAG",599)=="CONFLICT"
        assert snapshot(observer,1)==((2,5100,0,1),)
        assert publish_next(observer,1)==("WAIT_PLAN",3)
        assert execute(observer,"SELECT side,units FROM conversion_leg WHERE seq=1 AND member_id=1 ORDER BY side")==(
            ("WALLET",600),("BAG",600))
        assert execute(observer,"SELECT conflicting_units FROM conversion_dispute ORDER BY conflicting_units")==(
            (598,),(599,))
        assert execute(observer,"SELECT COUNT(*) FROM conversion_review")==((2,),)
        print("PASS concurrent new variant keeps member unknown; separately confirmed evidence resumes 5100 once")
        print("PASS original legs and both reviews remain; known replay does not reopen; other member unchanged")
        print("MySQL",execute(observer,"SELECT VERSION()")[0][0])


if __name__ == "__main__":
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]),exercise=exercise)
