"""Run real Redis and check qualification without modifying settled scores."""
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

server, cli = (str(Path(p).resolve()) for p in sys.argv[1:])

def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")

def interrupted(*_):
    raise SystemExit(143)

signal.signal(signal.SIGTERM, interrupted)
with TemporaryDirectory(prefix="redis-award-cutoff-") as folder:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def redis(*args, raw=False):
        output = subprocess.check_output(
            [cli, "-3", "-e", "-h", "127.0.0.1", "-p", str(port),
             "--raw" if raw else "--json", *args], encoding="utf-8",
            stderr=subprocess.PIPE, timeout=3)
        return output if raw else json.loads(output)

    with (Path(folder) / "server.log").open("w+", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [server, "--bind", "127.0.0.1", "--port", str(port),
             "--protected-mode", "yes", "--save", "", "--appendonly", "no",
             "--dir", folder, "--daemonize", "no"], stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 8
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    info = redis("INFO", "server", raw=True).splitlines()
                    if f"process_id:{proc.pid}" in info:
                        print(next(s for s in info if s.startswith("redis_version:")))
                        break
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    pass
                time.sleep(0.06)
            else:
                log.seek(0)
                raise RuntimeError(f"test Redis did not start or wrong PID:\n{log.read()}")

            base = "{award-demo}:closed:v7"
            seal, scores, eligible = (base + ":" + name for name in ("sealed", "scores", "eligible"))
            program = Path(__file__).with_name("eligible.lua").read_text()

            def filtered(version=base, keys=None):
                keys = keys or (seal, scores, eligible)
                flat = redis("EVAL_RO", program, "3", *keys, version)
                return list(zip(flat[::2], map(int, flat[1::2])))

            def rejects(error, *, version=base, keys=None):
                try:
                    filtered(version, keys)
                except subprocess.CalledProcessError as exc:
                    if error not in (exc.stdout or "") + (exc.stderr or ""):
                        raise
                else:
                    raise AssertionError(f"expected Redis refusal: {error}")

            def winners(rows):
                return [member for member, score in rows if score >= 100]

            equal(redis("ZADD", scores, "100", "A", "99", "B", "105", "C"), 3)
            equal(redis("SADD", eligible, "A", "B"), 2)
            rejects("not sealed")
            equal(redis("HSET", seal, "scores", "3", "eligible", "2"), 2)

            wrong = redis("ZINTER", "2", scores, eligible, "WITHSCORES")
            equal(wrong, [["B", 100], ["A", 101]])
            equal(winners(wrong), ["B", "A"])
            print("default SUM: B rises from 99 to 100 and wrongly qualifies")

            equal(filtered(), [("B", 99), ("A", 100)])
            equal(winners(filtered()), ["A"])
            equal(redis("ZSCORE", scores, "C"), 105)
            equal(redis("SISMEMBER", eligible, "C"), 0)
            print("weight 0 on membership: only A qualifies, C keeps 105 but is ineligible")

            v8 = "{award-demo}:closed:v8"
            empty = (v8 + ":sealed", v8 + ":scores", v8 + ":eligible")
            equal(redis("ZADD", empty[1], "110", "C"), 1)
            equal(redis("HSET", empty[0], "scores", "1", "eligible", "0"), 2)
            equal(filtered(v8, empty), [])
            rejects("version mismatch", keys=(seal, scores, empty[2]))
            # Simulate a missing key via deletion in this throwaway test only.
            equal(redis("DEL", eligible), 1)
            rejects("snapshot count mismatch")
            print("sealed empty = no winners; unsealed, wrong-version or missing data = reject")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
