from contextlib import contextmanager
from decimal import Decimal
from functools import partial
from pathlib import Path
import json
import signal
import socket
import subprocess
from sys import argv
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def score_pairs(payload):
    if payload and isinstance(payload[0], list):
        return [(identity, Decimal(str(score))) for identity, score in payload]
    return [(identity, Decimal(str(score))) for identity, score in zip(payload[::2], payload[1::2])]


def call(cli, port, mode, *arguments):
    return subprocess.run(
        [cli, mode, "-h", "127.0.0.1", "-p", str(port), *arguments],
        capture_output=True, text=True, check=True, timeout=4,
    )


def query(cli, port, *arguments):
    reply = call(cli, port, "--json", *arguments)
    if not reply.stdout.strip():
        raise AssertionError(reply.stderr)
    return json.loads(reply.stdout)


@contextmanager
def isolated_server(server, cli):
    with TemporaryDirectory(prefix="valkey-rank-") as path:
        root = Path(path)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        with (root / "server.log").open("w+") as log:
            process = subprocess.Popen(
                [server, "--bind", "127.0.0.1", "--port", str(port), "--protected-mode", "yes",
                 "--save", "", "--appendonly", "no", "--dir", path],
                stdout=log, stderr=log, text=True,
            )
            try:
                deadline = monotonic() + 8
                while monotonic() < deadline:
                    if process.poll() is not None:
                        log.seek(0)
                        raise AssertionError(log.read())
                    try:
                        info = call(cli, port, "--raw", "INFO", "server")
                        if not info.stdout.strip():
                            sleep(.025)
                            continue
                        if f"process_id:{process.pid}" in info.stdout.splitlines():
                            break
                        raise AssertionError("loopback port belongs to a different server process")
                    except subprocess.CalledProcessError:
                        sleep(.025)
                else:
                    raise AssertionError("server did not start")
                cmd = partial(query, cli, port)
                assert cmd("PING") == "PONG"
                yield cmd
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)


def verify(server, cli):
    script = Path(__file__).with_name("cutoff.lua").read_text()
    with isolated_server(server, cli) as cmd:
        key = "lab:warehouse:points"
        assert cmd("ZADD", key, "100", "1", "90", "9", "90", "10", "90", "11", "80", "12") == 5
        naive = cmd("ZRANGE", key, "0", "1", "REV")
        assert naive == ["1", "9"], naive

        def selected(k):
            result = score_pairs(cmd("EVAL_RO", script, "1", key, str(k)))
            # Business policy: higher score first; within ties, descending numeric ID.
            return [identity for identity, _score in sorted(result, key=lambda item: (-item[1], -int(item[0])))]

        tied = selected(2)
        assert tied == ["1", "11", "10", "9"], tied
        assert tied[:2] == ["1", "11"]
        assert selected(8) == ["1", "11", "10", "9", "12"]
        assert cmd("EVAL_RO", script, "1", "lab:empty", "2") == []
        print(f"default strict = {naive}; business strict = {tied[:2]}; include ties = {tied}")


def interrupt(*_):
    raise SystemExit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    if len(argv) != 3:
        raise SystemExit("usage: verify.py /path/to/valkey-server /path/to/valkey-cli")
    verify(*argv[1:])
