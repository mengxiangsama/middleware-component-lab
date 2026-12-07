import asyncio


async def missing_ack():
    queue = asyncio.Queue()
    await queue.put(("000022", -1))
    _ = await queue.get()  # A crashing worker left this item fetched but unacknowledged.
    assert queue.empty()
    try:
        await asyncio.wait_for(queue.join(), 0.10)
    except TimeoutError:
        print("empty queue without task_done: join times out")
    else:
        raise AssertionError("queue reported an unacknowledged item complete")
    # Dispose the synthetic unfinished accounting entry.
    queue.task_done()
    await queue.join()


async def reconcile(rows, last):
    queue = asyncio.Queue(maxsize=2)
    good, rejected = {}, {}

    async def worker():
        while True:
            item = await queue.get()
            try:
                if item is None:
                    return
                tracking, units = item
                if units <= 0:
                    rejected[tracking] = "nonpositive units"
                else:
                    good[tracking] = units
            finally:
                queue.task_done()

    async with asyncio.TaskGroup() as group:
        for _ in range(2):
            group.create_task(worker())
        for row in rows:
            await queue.put(row)
        for _ in range(2):
            await queue.put(None)
        await asyncio.wait_for(queue.join(), 2)
    assert queue.empty()
    assert set(good).isdisjoint(rejected) and len(good) + len(rejected) == len(rows)
    return last if rejected else good, rejected


async def main():
    await missing_ack()
    previous = {"000011": 1}
    bad = [("000021", 2), ("000022", -1), ("000023", 5)]
    result, failed = await reconcile(bad, previous)
    assert result == previous and list(failed) == ["000022"]
    good = [("000021", 2), ("000022", 3), ("000023", 5)]
    result, failed = await reconcile(good, previous)
    assert not failed and len(result) == 3 and sum(result.values()) == 10
    print("acknowledged rejection drains queue, but report stays at one old unit")
    print("corrected batch publishes 3 distinct shipments and 10 units")


asyncio.run(main())
