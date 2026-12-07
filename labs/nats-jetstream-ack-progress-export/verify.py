import asyncio
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

import nats
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import AckPolicy, ConsumerConfig


async def run(endpoint):
    first = await nats.connect(endpoint, allow_reconnect=False, connect_timeout=2)
    try:
        second = await nats.connect(endpoint, allow_reconnect=False, connect_timeout=2)
        try:
            a, b = first.jetstream(timeout=2), second.jetstream(timeout=2)
            for mode in ("control", "progress"):
                stream, subject = "LONG_" + mode.upper(), "long_export." + mode
                await a.add_stream(name=stream, subjects=[subject])
                await a.publish(subject, b"000021:7")
                durable = "workers"
                cfg = ConsumerConfig(durable_name=durable, ack_policy=AckPolicy.EXPLICIT, ack_wait=1.0)
                sa = await a.pull_subscribe(subject, durable=durable, stream=stream, config=cfg)
                sb = await b.pull_subscribe(subject, durable=durable, stream=stream)
                msg, = await sa.fetch(1, timeout=2)
                assert msg.metadata.num_delivered == 1
                assert (await a.consumer_info(stream, durable)).num_ack_pending == 1
                if mode == "control":
                    retry, = await sb.fetch(1, timeout=3)
                    assert retry.data == msg.data and retry.metadata.num_delivered == 2
                    await retry.ack_sync(timeout=2)
                    print("no_progress=REDELIVERED attempts=2")
                else:
                    async def progress():
                        for _ in range(20):  # this lab never renews forever
                            await msg.in_progress()
                            await first.flush(timeout=1)
                            await asyncio.sleep(0.2)
                    heartbeat = asyncio.create_task(progress())
                    try:
                        await sb.fetch(1, timeout=1.6)
                    except NatsTimeout:
                        assert (await a.consumer_info(stream, durable)).num_ack_pending == 1
                    else:
                        raise AssertionError("unexpected delivery while progress was reported")
                    finally:
                        heartbeat.cancel()
                        try:
                            await heartbeat
                        except asyncio.CancelledError:
                            pass
                    assert msg.data == b"000021:7"
                    tracking, units = msg.data.decode().split(":")
                    applied = {tracking: int(units)}
                    assert applied == {"000021": 7}
                    await msg.ack_sync(timeout=2)
                    print("progress=NO_REDELIVERY_OVER_1_6S before_commit_pending=1 completed_units=7")
                assert (await a.consumer_info(stream, durable)).num_ack_pending == 0
            print("final_ack_pending=0")
        finally:
            await second.close()
    finally:
        await first.close()


def main():
    prog = shutil.which(os.environ.get("NATS_BIN", "nats-server"))
    if not prog:
        raise SystemExit("Set NATS_BIN to a local nats-server executable.")
    print(subprocess.check_output([prog, "-v"], text=True, timeout=5).strip())
    with tempfile.TemporaryDirectory(prefix="nats-export-progress-") as tmp:
        root = Path(tmp)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        file = root / "nats.log"
        with file.open("wb") as log:
            proc = subprocess.Popen([prog, "-js", "-a", "127.0.0.1", "-p", str(port),
                                     "-sd", str(root / "data"), "--name", root.name],
                                    stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 8
                while "Server is ready" not in file.read_text():
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(file.read_text())
                    time.sleep(0.05)
                asyncio.run(run(f"nats://127.0.0.1:{port}"))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)


if __name__ == "__main__":
    main()
