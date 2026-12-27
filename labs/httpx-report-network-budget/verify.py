import asyncio
import hashlib
from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import httpx

from download import download_report

PIECES = [b"shipment,freight_cents\n", b"S-101,120\n", b"S-102,80\n", b"S-103,30\n",
          b"S-104,45\n", b"S-105,15\n"]
BODY = b"".join(PIECES)


async def main():
    tasks = set()
    cases = []
    async def handle(reader, writer):
        owner = asyncio.current_task()
        tasks.add(owner)
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ")[1]
            stall = path == b"/stall"
            prefix = b"".join(PIECES[:2])
            span = f"Content-Range: bytes 0-{len(prefix)-1}/{len(BODY)}\r\n".encode()
            replies = {
                b"/partial": (b"206 Partial Content", span, prefix),
                b"/empty": (b"204 No Content", b"", b""),
                b"/range": (b"200 OK", span, BODY),
                b"/short": (b"200 OK", b"", prefix),
                b"/wrong": (b"200 OK", b"", BODY.replace(b"120", b"920")),
                b"/extra": (b"200 OK", b"", BODY + PIECES[1]),
                b"/encoded": (b"200 OK", b"Content-Encoding: gzip\r\n", BODY),
                b"/retry": (b"200 OK", b"", BODY),
            }
            if path in replies:
                status, headers, body = replies[path]
                writer.write(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\n" + headers +
                             b"\r\n" + body)
                await writer.drain()
                return
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                         str(len(BODY)).encode() + b"\r\n\r\n")
            await writer.drain()
            for i, piece in enumerate(PIECES):
                if i:
                    await asyncio.sleep(1.1 if stall else 0.15)
                writer.write(piece)
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            tasks.discard(owner)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        async with server:
            root_url = "http://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            async with httpx.AsyncClient(timeout=httpx.Timeout(0.6), trust_env=False) as client:
                with TemporaryDirectory() as temp:
                    directory = Path(temp)
                    destination = directory / "report.csv"
                    previous = b"previous verified report\n"
                    destination.write_bytes(previous)
                    checks = TestCase()

                    async def fetch(path, budget):
                        await download_report(
                            client, root_url + path, destination, total_seconds=budget,
                            expected_size=len(BODY), expected_sha256=hashlib.sha256(BODY).hexdigest(),
                        )

                    for path in ("/partial", "/empty", "/range", "/short", "/wrong", "/extra", "/encoded"):
                        with checks.assertRaises(ValueError, msg=path):
                            await fetch(path, 3)
                        checks.assertEqual(destination.read_bytes(), previous)
                        checks.assertFalse(list(directory.glob("*.part")))
                    for _ in range(2):
                        await fetch("/retry", 3)
                        checks.assertEqual(destination.read_bytes(), BODY)
                        checks.assertFalse(list(directory.glob("*.part")))
                    cases.append("rejected=7 previous=kept retry=5 shipments replay=same")

                    start = monotonic()
                    await fetch("/paced", None)
                    assert monotonic() - start >= 0.6
                    assert destination.read_bytes() == BODY
                    cases.append("read timeout only: complete, exact CSV")

                    destination.write_bytes(b"previous verified report\n")
                    try:
                        await fetch("/paced", 0.35)
                    except TimeoutError:
                        assert destination.read_bytes() == b"previous verified report\n"
                        assert not list(directory.glob("*.part"))
                        cases.append("whole-body budget: timeout, old CSV preserved")
                    else:
                        raise AssertionError("expected whole-body timeout")

                    try:
                        await fetch("/stall", 3)
                    except httpx.ReadTimeout:
                        assert destination.read_bytes() == b"previous verified report\n"
                        assert not list(directory.glob("*.part"))
                        cases.append("single chunk stalls: ReadTimeout, old CSV preserved")
                    else:
                        raise AssertionError("expected per-read timeout")
    finally:
        active = list(tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
    print("\n".join(cases))


if __name__ == "__main__":
    asyncio.run(main())
