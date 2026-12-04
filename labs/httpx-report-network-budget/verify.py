import asyncio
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
            stall = request.split(b" ")[1] == b"/stall"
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
                    start = monotonic()
                    await download_report(client, root_url + "/paced", destination, total_seconds=None)
                    assert monotonic() - start >= 0.6
                    assert destination.read_bytes() == BODY
                    cases.append("read timeout only: complete, exact CSV")

                    destination.write_bytes(b"previous verified report\n")
                    try:
                        await download_report(client, root_url + "/paced", destination, total_seconds=0.35)
                    except TimeoutError:
                        assert destination.read_bytes() == b"previous verified report\n"
                        assert not list(directory.glob("*.part"))
                        cases.append("whole-body budget: timeout, old CSV preserved")
                    else:
                        raise AssertionError("expected whole-body timeout")

                    try:
                        await download_report(client, root_url + "/stall", destination, total_seconds=3)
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
