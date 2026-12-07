import asyncio
from contextvars import ContextVar
import sys
from threading import Barrier

trace = ContextVar("shipment_trace", default=None)


def blocking_carrier_call(shipment, units, rendezvous=None):
    if rendezvous is not None:
        rendezvous.wait(timeout=5)
    incoming = trace.get()
    token = trace.set(f"{shipment}:carrier")
    try:
        return (shipment, units, incoming, trace.get())
    finally:
        trace.reset(token)


async def export(shipment, units, trace_id, rendezvous):
    token = trace.set(trace_id)
    try:
        loop = asyncio.get_running_loop()
        baseline = await loop.run_in_executor(None, blocking_carrier_call, shipment, units)
        forwarded = await asyncio.to_thread(blocking_carrier_call, shipment, units, rendezvous)
        assert baseline == (shipment, units, None, f"{shipment}:carrier"), baseline
        assert forwarded == (shipment, units, trace_id, f"{shipment}:carrier"), forwarded
        assert trace.get() == trace_id
        return baseline, forwarded
    finally:
        trace.reset(token)


async def main():
    assert trace.get() is None
    rendezvous = Barrier(2)
    east, west = await asyncio.gather(export("000021", 2, "east-42", rendezvous),
                                      export("000042", 5, "west-57", rendezvous))
    reports = [east[1], west[1]]
    assert [x[:3] for x in reports] == [
        ("000021", 2, "east-42"), ("000042", 5, "west-57")
    ]
    assert sum(x[1] for x in reports) == 7
    assert trace.get() is None
    assert await asyncio.to_thread(trace.get) is None
    token = trace.set("creation")
    coro = asyncio.to_thread(trace.get)
    trace.reset(token)
    token = trace.set("execution")
    try:
        assert await coro == "execution"
    finally:
        trace.reset(token)
    assert trace.get() is None
    print("delayed coroutine read execution context, not creation context")
    print(f"Python={sys.version.split()[0]}")
    print(f"executor traces: {east[0][2]},{west[0][2]}")
    print(f"to_thread traces: {east[1][2]},{west[1][2]}; shipment rows=2 units=7; outer context empty")


if __name__ == "__main__":
    asyncio.run(main())
