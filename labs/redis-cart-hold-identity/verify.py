import argparse
import json
import os
import secrets
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time


# Keep the current value's TTL but mistakenly let an old request overwrite its identity.
PRESENCE_ONLY = """
local deadline = redis.call('HPEXPIRETIME', KEYS[1], 'FIELDS', 1, ARGV[1])[1]
if not deadline or deadline <= 0 then return 'MISSING' end
redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
return redis.call('HPEXPIREAT', KEYS[1], string.format('%.0f', deadline), 'FIELDS', 1, ARGV[1])
"""
SKU = "sku-000042"


def main(server, cli):
    server, cli = (str(Path(binary).resolve()) for binary in (server, cli))
    script = str(Path(__file__).with_name("update_hold.lua").resolve())
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDISCLI_")}

    def interrupt(_signum, _frame):
        raise SystemExit("verification interrupted")

    signal.signal(signal.SIGTERM, interrupt)
    with tempfile.TemporaryDirectory(prefix="redis-hold-") as area:
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        cmd = [cli, "-h", "127.0.0.1", "-p", str(port)]
        with (Path(area) / "server.log").open("w+") as log:
            proc = subprocess.Popen(
                [server, "--bind", "127.0.0.1", "--port", str(port),
                 "--save", "", "--appendonly", "no", "--dir", area, "--logfile", ""],
                cwd=area, env=env, stdout=log, stderr=log,
            )

            def command(*args):
                output = subprocess.check_output(
                    [*cmd, "--json", *map(str, args)], env=env, text=True,
                    timeout=3, stderr=subprocess.PIPE,
                )
                return json.loads(output)

            def set_hold(key, value, millis):
                command("HSET", key, SKU, value)
                assert command("HPEXPIRE", key, millis, "FIELDS", 1, SKU) == [1]
                return deadline(key)

            def deadline(key):
                return command("HPEXPIRETIME", key, "FIELDS", 1, SKU)[0]

            def update(key, hold, qty):
                return command("--eval", script, key, ",", SKU, hold, qty)

            def value(key):
                return command("HGET", key, SKU)

            try:
                ready = time.monotonic() + 5
                while proc.poll() is None and time.monotonic() < ready:
                    try:
                        if command("PING") == "PONG":
                            break
                    except subprocess.CalledProcessError:
                        time.sleep(0.05)
                else:
                    log.seek(0)
                    raise RuntimeError(log.read())
                info = subprocess.check_output(
                    [*cmd, "--raw", "INFO", "SERVER"], env=env, text=True, timeout=3
                ).splitlines()
                assert f"process_id:{proc.pid}" in info, info
                print(next(line for line in info if line.startswith("redis_version:")))

                guarded, naive = "lab:cart:guarded", "lab:cart:naive"
                for key in (guarded, naive):
                    command("HSET", key, "regular", "untouched")
                    assert set_hold(key, "R1|2", 1400) > 0
                until = time.monotonic() + 5
                while (value(guarded) is not None or value(naive) is not None) and time.monotonic() < until:
                    time.sleep(0.04)
                assert value(guarded) is None and value(naive) is None
                assert update(guarded, "R1", 3) == "MISSING" and value(guarded) is None
                print("R1 expired and late write cannot recreate missing field")

                new_naive = set_hold(naive, "R2|1", 20_000)
                new_guarded = set_hold(guarded, "R2|1", 20_000)
                assert command("EVAL", PRESENCE_ONLY, 1, naive, SKU, "R1|3") == [1]
                assert value(naive) == "R1|3" and deadline(naive) == new_naive
                print("existence only: late R1 overwrites R2's identity and units, TTL still looks correct")

                assert update(guarded, "R1", 3) == "STALE"
                assert update(guarded, "R1", 3) == "STALE"
                assert value(guarded) == "R2|1" and deadline(guarded) == new_guarded
                assert update(guarded, "R2", "2.5") == "INVALID"
                assert value(guarded) == "R2|1" and deadline(guarded) == new_guarded
                assert update(guarded, "R2", 2) == "UPDATED"
                assert value(guarded) == "R2|2" and deadline(guarded) == new_guarded
                assert command("HGET", guarded, "regular") == "untouched"
                print("identity gate: double late R1 rejected, valid R2 updates 1 -> 2 with exact original TTL")

                assert command("HSET", guarded, SKU, "R2|1") == 0
                assert update(guarded, "R2", 2) == "NO_DEADLINE"
                assert value(guarded) == "R2|1" and deadline(guarded) == -1
                assert command("HSET", guarded, SKU, "not-a-hold") == 0
                assert update(guarded, "R2", 2) == "BAD_VALUE"
                assert value(guarded) == "not-a-hold"
                print("malformed and permanent fields stay unchanged")
                constrained = set_hold(guarded, "R2|1", 20_000)
                password = secrets.token_hex(18)
                assert command("ACL", "SETUSER", "lab-writer", "on", ">" + password,
                               "~" + guarded, "+eval", "+hget", "+hpexpiretime", "+hset") == "OK"
                restricted = subprocess.check_output(
                    [*cmd, "--user", "lab-writer", "--json",
                     "--eval", script, guarded, ",", SKU, "R2", "2"],
                    env={**env, "REDISCLI_AUTH": password}, timeout=3, text=True,
                    stderr=subprocess.PIPE,
                )
                assert json.loads(restricted) == "DENIED"
                assert value(guarded) == "R2|1" and deadline(guarded) == constrained
                print("ACL without HPEXPIREAT: denied before overwrite; value and TTL intact")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
    print("PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--cli", required=True)
    args = parser.parse_args()
    main(args.server, args.cli)
