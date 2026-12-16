"""Real Redis single-node sliding idle expiration with an absolute cutoff."""
import argparse
from contextlib import closing
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

import redis

from app import client, session_key
from verify import stop

HERE = Path(__file__).resolve().parent


def now_ms(store):
    seconds, micros = store.time()
    return seconds * 1000 + micros // 1000


def verify(binary, root):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with (root / "redis.log").open("wb") as log, closing(client(port)) as auth, closing(client(port)) as logout:
        proc = subprocess.Popen([str(binary), "--bind", "127.0.0.1", "--port", str(port),
                                 "--dir", str(root), "--save", "", "--appendonly", "no",
                                 "--protected-mode", "yes"], stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 8
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    assert auth.ping()
                    assert auth.info("server")["process_id"] == proc.pid
                    break
                except redis.RedisError:
                    time.sleep(.05)
            else:
                raise RuntimeError("isolated Redis did not start")
            touch = auth.register_script((HERE / "touch-session.lua").read_text())

            def issued(name, absolute=60_000, idle=15_000):
                # Only the login path creates new, never-reused keys.
                key = session_key("fixture-" + name)
                clock = now_ms(auth)
                end = clock + absolute
                with auth.pipeline(transaction=True) as pipe:
                    pipe.hset(key, mapping={"user": "member", "hard_until_ms": end})
                    pipe.pexpireat(key, clock + idle)
                    assert pipe.execute() == [2, True]
                return key, end

            a, maximum = issued("a")
            b, _ = issued("b")
            first = auth.execute_command("PEXPIRETIME", a)
            assert touch(keys=[a], args=[30_000]) == "member"
            extended = auth.execute_command("PEXPIRETIME", a)
            assert first < extended < maximum
            assert touch(keys=[a], args=[90_000]) == "member"
            assert auth.execute_command("PEXPIRETIME", a) == maximum
            assert logout.delete(a) == 1
            assert touch(keys=[a], args=[30_000]) is None and auth.pttl(a) == -2
            assert touch(keys=[b], args=[30_000]) == "member"
            print("touch extends idle deadline but not past hard deadline; logout after touch keeps A absent and B active")

            c, _ = issued("c")
            assert logout.delete(c) == 1
            assert touch(keys=[c], args=[30_000]) is None and auth.pttl(c) == -2
            assert logout.delete(c) == 0
            print("logout before touch: missing session stays missing; repeated logout changes nothing")

            soft, _ = issued("soft", idle=120)
            deadline = time.monotonic() + 3
            while auth.exists(soft) and time.monotonic() < deadline:
                time.sleep(.015)
            assert touch(keys=[soft], args=[30_000]) is None and not auth.exists(soft)

            # Deliberately leave a Redis TTL longer than the original absolute validity
            # to show the script checks the deadline independently of key presence.
            hard, hard_end = issued("hard", absolute=120)
            deadline = time.monotonic() + 3
            while now_ms(auth) < hard_end and time.monotonic() < deadline:
                time.sleep(.015)
            assert auth.exists(hard) and touch(keys=[hard], args=[30_000]) is None
            assert auth.pttl(hard) == -2
            print("real idle expiration and expired hard deadline both reject; Redis", auth.info("server")["redis_version"])
        finally:
            stop(proc)


def terminate(*_):
    raise SystemExit("interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    with TemporaryDirectory(prefix="sliding-session-") as temp:
        verify(parser.parse_args().redis_server.resolve(), Path(temp))
    assert not Path(temp).exists()
    print("temporary session instance removed")
