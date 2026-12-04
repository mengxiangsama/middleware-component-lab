from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event as ThreadEvent, Lock

import anyio


async def report_run(root: Path, abandon: bool):
    limit = anyio.CapacityLimiter(1)
    gate, first_exited = ThreadEvent(), ThreadEvent()
    first_started, second_started, first_returned = anyio.Event(), anyio.Event(), anyio.Event()
    first_scope = anyio.CancelScope()
    lock = Lock()
    active = peak = 0

    def write_report(name: str):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
        try:
            event = first_started if name == "first" else second_started
            anyio.from_thread.run_sync(event.set)
            if name == "first" and not gate.wait(5):
                raise TimeoutError("first report gate did not open")
            (root / name).write_text(f"{name}: 200 cents\n", encoding="utf-8")
        finally:
            with lock:
                active -= 1
            if name == "first":
                first_exited.set()

    async def first_request():
        with first_scope:
            await anyio.to_thread.run_sync(write_report, "first", limiter=limit,
                                           abandon_on_cancel=abandon)
        first_returned.set()

    async def second_request():
        await anyio.to_thread.run_sync(write_report, "second", limiter=limit)

    with anyio.fail_after(4):
        async with anyio.create_task_group() as group:
            try:
                group.start_soon(first_request)
                await first_started.wait()
                first_scope.cancel()
                group.start_soon(second_request)
                if abandon:
                    await first_returned.wait()
                    await second_started.wait()
                    assert not first_exited.is_set(), "abandoned worker already stopped"
                    assert peak == 2, peak
                else:
                    while not limit.statistics().tasks_waiting:
                        await anyio.sleep(0.001)
                    assert not second_started.is_set()
                    assert not first_returned.is_set()
                    assert peak == 1, peak
            finally:
                gate.set()
        while not first_exited.is_set():
            await anyio.sleep(0.001)
    assert all((root / label).read_text() == f"{label}: 200 cents\n"
               for label in ("first", "second"))
    assert peak == (2 if abandon else 1)
    return peak


async def main():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for abandon in (False, True):
            testdir = root / str(abandon)
            testdir.mkdir()
            peak = await report_run(testdir, abandon)
            print(f"abandon_on_cancel={abandon}: worker peak={peak}; both real files verified")


if __name__ == "__main__":
    anyio.run(main, backend="asyncio")
