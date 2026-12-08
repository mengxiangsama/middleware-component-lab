#!/usr/bin/env python3
from contextlib import closing
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HOME = Path(__file__).resolve().parent

def run(server_binary, cli_binary):
    with TemporaryDirectory(prefix="redis-shipment-ack-guard-") as folder:
        root = Path(folder)
        with closing(socket.socket()) as bound:
            bound.bind(("127.0.0.1", 0))
            port = bound.getsockname()[1]
        with (root / "redis.log").open("w+") as log:
            server = subprocess.Popen([str(server_binary), "--bind", "127.0.0.1", "--port", str(port),
                                       "--protected-mode", "yes", "--dir", folder,
                                       "--save", "", "--appendonly", "no"],
                                      stdout=log, stderr=log)
            def command(*args):
                stdout = subprocess.check_output([str(cli_binary), "--json", "-h", "127.0.0.1",
                                                  "-p", str(port), *args], text=True, timeout=3)
                return json.loads(stdout)
            try:
                for _ in range(80):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.12):
                            break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("owned Redis stopped")
                        time.sleep(0.035)
                else:
                    raise RuntimeError("owned Redis did not start")
                assert command("PING") == "PONG"
                identity = subprocess.check_output([str(cli_binary), "--raw", "-h", "127.0.0.1",
                                                    "-p", str(port), "INFO", "server"], text=True, timeout=3)
                assert "redis_version:7.4.12" in identity and f"process_id:{server.pid}" in identity

                def deliver(key):
                    event = command("XADD", key, "*", "shipment", "000042")
                    assert command("XGROUP", "CREATE", key, "dispatch", "0-0") == "OK"
                    fresh = command("XREADGROUP", "GROUP", "dispatch", "worker-a", "COUNT", "1",
                                    "STREAMS", key, ">")
                    assert event in json.dumps(fresh)
                    a = command("XPENDING", key, "dispatch", event, event, "1")[0]
                    assert a[1] == "worker-a" and a[3] == 1
                    claimed = command("XAUTOCLAIM", key, "dispatch", "worker-b", "0", "0-0",
                                      "COUNT", "1")
                    assert claimed[1][0][0] == event
                    b = command("XPENDING", key, "dispatch", event, event, "1")[0]
                    assert b[1] == "worker-b" and b[3] == 2
                    return event

                first = deliver("raw-lab")
                assert command("XACK", "raw-lab", "dispatch", first) == 1
                assert command("XPENDING", "raw-lab", "dispatch", first, first, "1") == []
                assert command("XRANGE", "raw-lab", first, first)[0][0] == first
                assert command("XAUTOCLAIM", "raw-lab", "dispatch", "third", "0", "0-0")[1] == []

                event = deliver("guarded-lab")
                script = (HOME / "ack.lua").read_text()

                def ack(worker, generation):
                    return command("EVAL", script, "1", "guarded-lab", "dispatch", event, worker, generation)

                assert ack("worker-a", "1") == 0
                assert ack("worker-b", "1") == 0
                current, = command("XPENDING", "guarded-lab", "dispatch", event, event, "1")
                assert current[1] == "worker-b" and current[3] == 2
                assert command("HSET", "synthetic-dispatch-ledger", event, "done:000042") == 1
                assert ack("worker-b", "2") == 1 and ack("worker-b", "2") == 0
                assert command("XPENDING", "guarded-lab", "dispatch", event, event, "1") == []
                assert command("HGET", "synthetic-dispatch-ledger", event) == "done:000042"
            except Exception:
                log.seek(0)
                print(log.read()[-3000:], file=sys.stderr)
                raise
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(3)
    print(f"Redis7.4.12 raw_old_ack=1 raw_reclaim_empty=true stream_kept=true "
          f"guard_old_ack=0 guard_old_generation=0 owner=worker-b/delivery2 "
          f"new_ack=1 duplicate_ack=0 synthetic_ledger=done temp_removed={not root.exists()}")

def stop(*_):
    raise SystemExit("interrupted")

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    run(*(Path(name).resolve() for name in sys.argv[1:]))
