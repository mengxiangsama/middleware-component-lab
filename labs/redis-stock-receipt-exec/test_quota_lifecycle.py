"""Use two real Redis connections to cancel one held quota without double return."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import signal
import sys

from verify import expect, instance, interrupted

HERE = Path(__file__).resolve().parent


def run(db):
    expect(db.info("server")["redis_version"], "7.4.12")
    key = "preview-quota:sku:7"
    lua = (HERE/"quota-lifecycle.lua").read_text()
    script = db.register_script(lua)

    def seed(round_id, capacity):
        db.hset(key, mapping={"round":round_id, "available":capacity, "capacity":capacity})

    def call(round_id, request, op, *args):
        return script(keys=[key], args=[round_id,request,op,*args])

    seed("week-1", 5)
    expect(call("week-1","not-issued","cancel"),[b"UNKNOWN_REQUEST"])
    expect(call("week-1","R1","reserve",2),[b"HELD",2])
    expect(call("week-1","R1","reserve",2),[b"HELD_REPLAY",2])
    expect(db.hget(key,"available"),b"3")
    expect(call("week-1","R1","cancel",3),[b"INVALID"])
    expect(db.hget(key,"available"),b"3")

    # Simulate a bad legacy write: no saturating update or receipt flip.
    db.hset(key,"available",4)
    expect(call("week-1","R1","cancel"),[b"BAD_STOCK"])
    expect(db.hmget(key,"available","request:R1"),[b"4",b"H:2"])
    db.hset(key,"available",3)

    gate = Barrier(2)
    def cancel_on_own_connection():
        with db.client() as conn:
            gate.wait(timeout=3)
            return script(keys=[key],args=["week-1","R1","cancel"],client=conn)
    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(cancel_on_own_connection) for _ in range(2)]
        expect(sorted(j.result(timeout=5) for j in jobs),[[b"CANCELLED",2],[b"CANCEL_REPLAY",2]])
    expect(db.hmget(key,"available","request:R1"),[b"5",b"C:2"])
    expect(call("week-1","R2","reserve",4),[b"HELD",4])
    expect(call("week-1","R1","reserve",2),[b"CANCELLED",2])
    expect(call("week-1","R1","reserve",1),[b"CONFLICT"])
    expect(call("week-1","R1","cancel"),[b"CANCEL_REPLAY",2])
    expect(db.hmget(key,"available","request:R1","request:R2"),[b"1",b"C:2",b"H:4"])

    # Close the entire old round; this is controlled setup, not a live migration.
    db.delete(key)
    expect(call("week-1","R1","cancel"),[b"MISSING_ROUND"])
    seed("week-2", 6)
    expect(call("week-2","R1","reserve",3),[b"HELD",3])
    expect(call("week-1","R1","cancel"),[b"STALE_ROUND"])
    expect(call("week-1","R1","reserve",2),[b"STALE_ROUND"])
    expect(db.hmget(key,"available","request:R1"),[b"3",b"H:3"])
    expect(call("week-2","R1","cancel"),[b"CANCELLED",3])
    expect(db.hmget(key,"available","request:R1"),[b"6",b"C:3"])
    print("PASS Redis 7.4.12: 5 -> 3 -> 5 with two cancel callers; later hold leaves 1")
    print("PASS old replay cannot reopen R1 or credit week-2 despite same request ID; 6 -> 3 -> 6")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    with instance(str(Path(sys.argv[1]).resolve())) as client:
        run(client)
