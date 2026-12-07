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
            for mode in (AckPolicy.ALL, AckPolicy.EXPLICIT):
                stream, subject = "PACK_" + mode.value.upper(), "packing." + mode.value
                await a.add_stream(name=stream, subjects=[subject])
                await a.publish(subject, b"000021:2")
                await a.publish(subject, b"000042:5")
                consumer = "workers"
                cfg = ConsumerConfig(durable_name=consumer, ack_policy=mode, ack_wait=1.0)
                sa = await a.pull_subscribe(subject, durable=consumer, stream=stream, config=cfg)
                sb = await b.pull_subscribe(subject, durable=consumer, stream=stream)
                early, = await sa.fetch(1, timeout=2)
                late, = await sb.fetch(1, timeout=2)
                assert early.data == b"000021:2" and late.data == b"000042:5"
                assert (await a.consumer_info(stream, consumer)).num_ack_pending == 2
                # In this fixture the first worker has not finished applying its work.
                applied = {"000042": 5}
                await late.ack_sync(timeout=2)
                pending = (await a.consumer_info(stream, consumer)).num_ack_pending
                if mode == AckPolicy.ALL:
                    assert pending == 0
                    try:
                        await sb.fetch(1, timeout=1.4)
                    except NatsTimeout:
                        pass
                    else:
                        raise AssertionError("unexpected replay after AckAll")
                    assert sum(applied.values()) == 5
                    print("AckAll: pending=0; no earlier replay; applied 5 of 7")
                else:
                    assert pending == 1
                    retry, = await sb.fetch(1, timeout=3)
                    assert retry.data == early.data and retry.metadata.num_delivered == 2
                    applied["000021"] = 2
                    await retry.ack_sync(timeout=2)
                    assert (await a.consumer_info(stream, consumer)).num_ack_pending == 0
                    assert sum(applied.values()) == 7
                    print("AckExplicit: pending=1; earlier message redelivered; applied all 7")
        finally:
            await second.close()
    finally:
        await first.close()


def main():
    prog = shutil.which(os.environ.get("NATS_BIN", "nats-server"))
    if not prog:
        raise SystemExit("Set NATS_BIN to a local nats-server executable.")
    print(subprocess.check_output([prog, "-v"], text=True, timeout=5).strip())
    with tempfile.TemporaryDirectory(prefix="nats-shipment-ack-") as tmp:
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
