"""Hard-stop only the test Redis; recover a persisted PEL against current MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify_rdb import effects, finish
from verify_restart import ack, read, ticket
from verify_trim import GROUP, LAB, STREAM, apply_local, interrupt, isolated_redis, main, publish_ready, sql


def exercise(cfg, redis, cli, root):
    store = root / "aof-redis-instance"
    store.mkdir()
    owned = []
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db,"SELECT VERSION(),@@default_storage_engine") == (("8.0.46","InnoDB"),)
        assert sql(db,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db,"CREATE DATABASE shipment_aof_lab")
        db.select_db("shipment_aof_lab")
        for statement in (LAB/"schema.sql").read_text().split(";"):
            if statement.strip():
                sql(db,statement)
        sql(db, """INSERT INTO shipment_task VALUES (101,'READY','2000-01-01'),
                   (102,'READY','2000-01-01'), (103,'READY','2000-01-01'),
                   (104,'READY','2000-01-01'), (105,'RUNNING','2000-01-01'),
                   (106,'READY',UTC_TIMESTAMP() + INTERVAL 1 DAY)""")
        with isolated_redis(redis,cli,store,aof=True,process_ready=owned.append) as call:
            assert call("XGROUP","CREATE",STREAM,GROUP,"0-0","MKSTREAM") == "OK"
            for i in range(1,4):
                assert call("XADD",STREAM,f"{i}-0","task_id",100+i) == f"{i}-0"
            assert read(call,STREAM,worker="previous") == [("1-0",101),("2-0",102),("3-0",103)]
            assert finish(db,call,"previous","1-0",101) == ("DONE",1)
            assert apply_local(db,102) == "DONE"  # DB commit before Redis ACK
            assert effects(db) == ((101,1),(102,1))
            prior = ticket(call,STREAM,"2-0")
            assert call("XPENDING",STREAM,GROUP)[0] == 2
            assert (store/"appendonlydir"/"appendonly.aof.manifest").is_file()
            assert not (store/"dump.rdb").exists()
            owned[0].kill()
            assert owned[0].wait(timeout=5) == -signal.SIGKILL
    print("SIGKILL after 101 ACK, 102 DB commit without ACK, 103 unprocessed, 104 never enqueued")

    with closing(pymysql.connect(**(cfg | {"database":"shipment_aof_lab"}))) as db,          isolated_redis(redis,cli,store,aof=True) as call:
        assert call("XPENDING",STREAM,GROUP)[0] == 2
        assert ticket(call,STREAM,"2-0") == prior
        assert not read(call,STREAM,worker="fresh")
        claim = call("XAUTOCLAIM",STREAM,GROUP,"fresh",0,"0-0","COUNT",10)
        assert claim == ["0-0",[["2-0",["task_id","102"]],["3-0",["task_id","103"]]],[]],claim
        assert ack(call,prior) == 0
        assert finish(db,call,"fresh","2-0",102) == ("REPLAY",1)
        assert finish(db,call,"fresh","3-0",103) == ("DONE",1)
        assert call("XPENDING",STREAM,GROUP)[0] == 0
        assert effects(db) == ((101,1),(102,1),(103,1))
        queued = publish_ready(db,call)
        assert len(queued) == 1 and queued[0][0] == 104
        assert read(call,STREAM,worker="fresh") == [(queued[0][1],104)]
        assert finish(db,call,"fresh",queued[0][1],104) == ("DONE",1)
        assert call("XPENDING",STREAM,GROUP)[0] == 0 and not publish_ready(db,call)
        assert effects(db) == ((101,1),(102,1),(103,1),(104,1))
        assert sql(db,"SELECT task_id,status FROM shipment_task WHERE task_id>104 ORDER BY task_id") == (
            (105,"RUNNING"),(106,"READY"))
    print("AOF retained PEL 102/103 but not acknowledged 101; 102 replay + 103 done, old ACK refused")
    print("PEL then empty but MySQL scan recovered unseen 104; effects 101..104 exactly once; 105/106 untouched")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions for the AOF lab")
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,interrupt)
    mysqld,base,aio,redis,cli,root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld,base,aio,exercise=lambda cfg,_: exercise(cfg,redis,cli,root))
