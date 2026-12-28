"""Race two independently verified downloads against a real local server."""
import asyncio
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import httpx

from download import download_report, download_version, latest_report
from verify import BODY

NEW = BODY.replace(b"120", b"920")


async def exercise(root, base, client, waiting, release):
    target = root / "current.csv"

    async def fetch(path, body):
        await download_report(client, base + path, target, total_seconds=5,
                              expected_size=len(body), expected_sha256=hashlib.sha256(body).hexdigest())

    older = asyncio.create_task(fetch("/old", BODY))
    try:
        await asyncio.wait_for(waiting.wait(), 3)
        await fetch("/new", NEW)
        assert target.read_bytes() == NEW
    finally:
        release.set()
        await older
    assert target.read_bytes() == BODY
    print("shared path: S-101 regressed from 920 to 120")
    waiting.clear()
    release.clear()
    reports = root / "series"
    reports.mkdir()
    checks = TestCase()

    async def versioned(path, body, version):
        return await download_version(
            client, base + path, reports, version=version, total_seconds=5,
            expected_size=len(body), expected_sha256=hashlib.sha256(body).hexdigest(),
        )

    with checks.assertRaises(FileNotFoundError):
        latest_report(reports)
    older = asyncio.create_task(versioned("/old", BODY, 9))
    try:
        await asyncio.wait_for(waiting.wait(), 3)
        newer = await versioned("/new", NEW, 10)
        assert latest_report(reports) == newer
    finally:
        release.set()
        prior = await older
    assert prior.read_bytes() == BODY and latest_report(reports).read_bytes() == NEW
    assert await versioned("/new", NEW, 10) == newer
    with checks.assertRaisesRegex(ValueError, "conflicting report version"):
        await versioned("/old", BODY, 10)
    with checks.assertRaisesRegex(ValueError, "differs from manifest"):
        await versioned("/old", NEW, 11)
    for invalid in (True, -1, 0, 10**19):
        with checks.assertRaisesRegex(ValueError, "invalid report version"):
            await versioned("/new", NEW, invalid)
    assert set(reports.iterdir()) == {prior, newer}
    assert latest_report(reports) == newer and newer.read_bytes() == NEW
    print("v9 late; v10 S-101=920; replay unchanged; conflict and corrupt v11 rejected")

    results = await asyncio.gather(versioned("/new", NEW, 12), versioned("/old", BODY, 12),
                                   return_exceptions=True)
    winner = latest_report(reports)
    assert results.count(winner) == 1 and winner not in (prior, newer)
    assert sum(isinstance(x, ValueError) and str(x) == "conflicting report version"
               for x in results) == 1
    assert winner.read_bytes() == (NEW if results[0] == winner else BODY)
    assert set(reports.iterdir()) == {prior, newer, winner}
    print("same version race: one winner, one conflict, no temporary files")


async def main():
    waiting, release = asyncio.Event(), asyncio.Event()
    tasks = set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        tasks.add(task)
        try:
            path = (await reader.readuntil(b"\r\n\r\n")).split(b" ")[1]
            if path == b"/old":
                waiting.set()
                await release.wait()
            body = NEW if path == b"/new" else BODY
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            tasks.discard(task)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        async with server, httpx.AsyncClient(trust_env=False, timeout=5) as client:
            base = "http://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            with TemporaryDirectory() as tmp:
                await exercise(Path(tmp), base, client, waiting, release)
    finally:
        release.set()
        if tasks:
            await asyncio.gather(*tasks)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    asyncio.run(main())
