"""Exercise real coroutine cancellation and cleanup around a report publication."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory


class BadWarehouse(Exception):
    pass


async def west(draft, started, finish):
    draft.write_text("west draft", encoding="utf-8")
    started.set()
    try:
        await finish.wait()
        return 5
    finally:
        draft.unlink()


async def east(started):
    await started.wait()
    raise BadWarehouse("east manifest missing")


async def verify(root):
    report = root / "published.txt"
    report.write_text("last=1", encoding="utf-8")
    draft = root / "west.tmp"

    started, finish = asyncio.Event(), asyncio.Event()
    running = asyncio.create_task(west(draft, started, finish))
    try:
        await asyncio.gather(east(started), running)
    except BadWarehouse:
        assert not running.done() and draft.is_file()
        assert report.read_text() == "last=1"
    else:
        raise AssertionError("expected gather error")
    finally:
        finish.set()
        await running  # Explicitly join and clean our legacy comparison.
    assert not draft.exists()
    print("gather_error=WEST_STILL_RUNNING then_explicitly_joined")

    started, finish = asyncio.Event(), asyncio.Event()
    try:
        async with asyncio.TaskGroup() as group:
            sibling = group.create_task(west(draft, started, finish))
            group.create_task(east(started))
    except* BadWarehouse as errors:
        assert len(errors.exceptions) == 1
        assert sibling.cancelled() and not draft.exists()
        assert report.read_text() == "last=1"
    else:
        raise AssertionError("expected grouped error")
    print("taskgroup_error=WEST_CANCELLED_AND_CLEAN report=last=1")

    async def east_ok():
        return 2

    started, finish = asyncio.Event(), asyncio.Event()
    finish.set()
    async with asyncio.TaskGroup() as group:
        a = group.create_task(east_ok())
        b = group.create_task(west(draft, started, finish))
    assert not draft.exists()
    next_report = root / "publish.tmp"
    next_report.write_text(f"last={a.result() + b.result()}", encoding="utf-8")
    next_report.replace(report)
    assert report.read_text() == "last=7"
    print("taskgroup_success=COMPLETE report=last=7")


async def main(root):
    async with asyncio.timeout(5):
        await verify(root)


with TemporaryDirectory(prefix="warehouse-taskgroup-") as directory:
    asyncio.run(main(Path(directory)))
