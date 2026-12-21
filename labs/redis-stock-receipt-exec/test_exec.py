"""Real Redis transaction contrast: runtime error versus a single business write."""
from pathlib import Path
import signal
import sys

from redis.exceptions import ResponseError
from verify import expect, instance, interrupted

HERE = Path(__file__).resolve().parent


def run(db):
    db.set("old-stock", "5")
    db.set("old-receipts", "not-a-hash")
    with db.pipeline(transaction=True) as tx:
        replies = tx.decrby("old-stock", 2).hset("old-receipts", "R1", 2).execute(raise_on_error=False)
    expect(replies[0], 3)
    expect(isinstance(replies[1], ResponseError), True)
    expect(db.get("old-stock"), b"3")
    expect(db.get("old-receipts"), b"not-a-hash")
    print("EXEC runtime error: stock=3, no receipt")

    lua = (HERE / "reserve.lua").read_text()
    key = "sku-quota:7"
    call = lambda req, count: db.eval(lua, 1, key, req, count)
    db.hset(key, mapping={"available": 5})
    expect(call("R1", "2.0"), [b"INVALID"])
    expect(call("R1", "9"), [b"INSUFFICIENT"])
    expect(db.hgetall(key), {b"available": b"5"})
    expect(call("R1", "2"), [b"ACCEPTED", b"2"])
    expect(call("R1", "2"), [b"REPLAY", b"2"])
    expect(call("R1", "1"), [b"CONFLICT"])
    expect(db.hgetall(key), {b"available": b"3", b"request:R1": b"2"})
    expect(call("R2", "3"), [b"ACCEPTED", b"3"])
    expect(call("R2", "3"), [b"REPLAY", b"3"])
    expect(db.hgetall(key), {b"available": b"0", b"request:R1": b"2", b"request:R2": b"3"})
    print("validated write: 5 -> 3 -> 0; receipt on each accepted request, replay unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    with instance(str(Path(sys.argv[1]).resolve())) as client:
        print("Redis", client.info("server")["redis_version"])
        run(client)
