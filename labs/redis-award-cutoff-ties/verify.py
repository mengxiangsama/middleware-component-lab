"""Run a throwaway real Redis and compare top-N and cutoff-tie policies."""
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

            key = "lab:closed-award:2026-12:v1"
            equal(redis("ZADD", key, "150", "31", "140", "22", "130", "20",
                        "120", "18", "100", "9", "100", "10", "90", "1"), 7)
            top = redis("ZRANGE", key, "0", "4", "REV", "WITHSCORES")
            equal(top, [["31", 150], ["22", 140], ["20", 130], ["18", 120], ["9", 100]])
            equal(redis("ZREVRANK", key, "9"), 4)
            equal(redis("ZREVRANK", key, "10"), 5)
            cutoff = top[-1][1]
            included = redis("ZRANGE", key, "+inf", str(cutoff), "BYSCORE", "REV", "WITHSCORES")
            equal(included, top + [["10", 100]])

            def winners_with_scores_tied(rows):
                ranked = []
                rank, prior = 0, None
                for offset, (member, score) in enumerate(rows, 1):
                    if prior != score:
                        rank, prior = offset, score
                    ranked.append((member, rank))
                return ranked

            ranks = winners_with_scores_tied(included)
            equal(ranks[-2:], [("9", 5), ("10", 5)])
            numeric_top = sorted(included, key=lambda row: (-row[1], -int(row[0])))[:5]
            equal(numeric_top[-1], ["10", 100])
            equal([row[0] for row in included].count("1"), 0)
            print(f"raw_top5={','.join(member for member, _ in top)} cutoff={cutoff}")
            print(f"include_ties={','.join(f'{member}:{rank}' for member, rank in ranks)}")
            print(f"numeric_id_desc_top5={','.join(member for member, _ in numeric_top)}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
