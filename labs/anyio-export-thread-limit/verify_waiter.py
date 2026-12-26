"""One application task group, one event loop, one frozen report per key."""
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

import anyio


@dataclass
class Ticket:
    done: anyio.Event = field(default_factory=anyio.Event)
    path: Path | None = None
    failed: bool = False


class Exports:
    def __init__(self, group, write):
        self.group = group
        self.write = write
        self.jobs = {}
        self.slots = anyio.CapacityLimiter(1)

    def submit(self, key):
        # Called on the application loop without a checkpoint. No waiting queue.
        if key in self.jobs:
            return self.jobs[key]
        ticket = Ticket()
        self.slots.acquire_on_behalf_of_nowait(ticket.done)
        self.jobs[key] = ticket
        try:
            self.group.start_soon(self._run, key, ticket)
        except BaseException:
            del self.jobs[key]
            self.slots.release_on_behalf_of(ticket.done)
            raise
        return ticket

    async def _run(self, key, ticket):
        try:
            ticket.path = await anyio.to_thread.run_sync(
                self.write, key, abandon_on_cancel=False
            )
        except OSError:
            ticket.failed = True
        finally:
            self.slots.release_on_behalf_of(ticket.done)
            ticket.done.set()


async def verify(root):
    started, detached = anyio.Event(), anyio.Event()
    gate, lock = Event(), Lock()
    active = peak = 0
    calls = []

    def write(key):
        nonlocal active, peak
        with lock:
            calls.append(key)
            active += 1
            peak = max(peak, active)
        try:
            if key == "A":
                anyio.from_thread.run_sync(started.set)
                if not gate.wait(5):
                    raise TimeoutError("test gate")
            dest = root / {"A": "first.csv", "B": "second.csv", "C": "third.csv"}[key]
            with dest.open("x", encoding="utf-8") as f:
                f.write(f"shipment,fen\n{key},200\n")
            return dest
        finally:
            with lock:
                active -= 1

    async with anyio.create_task_group() as group:
        exports = Exports(group, write)
        scope = anyio.CancelScope()

        async def request():
            with scope:
                await exports.submit("A").done.wait()
                raise AssertionError("request waited for completion")
            detached.set()

        try:
            group.start_soon(request)
            await started.wait()
            scope.cancel()
            await detached.wait()
            first = exports.submit("A")
            assert not first.done.is_set() and not list(root.iterdir())
            try:
                exports.submit("B")
            except anyio.WouldBlock:
                assert "B" not in exports.jobs and calls == ["A"]
            else:
                raise AssertionError("accepted overlapping export")
        finally:
            gate.set()

        await first.done.wait()
        assert exports.submit("A") is first
        assert first.path.read_text() == "shipment,fen\nA,200\n"
        # A preexisting destination raises a real FileExistsError.
        existing = root / "second.csv"
        existing.write_text("preserve")
        failed = exports.submit("B")
        await failed.done.wait()
        assert failed.failed and failed.path is None and existing.read_text() == "preserve"
        assert exports.submit("B") is failed
        last = exports.submit("C")
        await last.done.wait()
        assert last.path.read_text() == "shipment,fen\nC,200\n"
        assert peak == 1 and active == exports.slots.borrowed_tokens == 0
        assert calls == ["A", "B", "C"]
        print("A detached, B busy, A written once; B collision retained, C written; peak=1")


async def main():
    with TemporaryDirectory() as folder, anyio.fail_after(10):
        await verify(Path(folder))


if __name__ == "__main__":
    anyio.run(main, backend="asyncio")
