"""Run independent JVM receivers against one disposable loopback PostgreSQL primary."""
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess as sp
import sys
import time


def replay(work, cp, port, password):
    env = dict(os.environ, INBOX_PORT=str(port), INBOX_PASSWORD=password)
    for phase, expected in [("register", 0), ("before", 71), ("retry", 0),
                            ("after", 72), ("recover", 0), ("withdraw", 73),
                            ("race", 0), ("restart", 0)]:
        p = sp.run(["java", "-Djava.awt.headless=true", "-cp", cp, "VerifyInbox", phase],
                   cwd=work, env=env, timeout=45)
        if p.returncode != expected:
            raise RuntimeError(f"receiver {phase}: expected {expected}, got {p.returncode}")


def main(work, cp):
    server = work / "server"
    data = work / "data"
    password = secrets.token_urlsafe(24)
    key = work / "init-password"
    with open(key, "x", opener=lambda p, f: os.open(p, f, 0o600)) as out:
        out.write(password + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(LD_LIBRARY_PATH=str(server / "lib"), LC_ALL="C")
    sp.run([server / "bin/initdb", "-D", data, "-U", "lab", "--no-locale", "--encoding=UTF8",
            "--auth-host=scram-sha-256", "--auth-local=reject", "--pwfile", key],
           env=env, check=True, stdout=sp.DEVNULL, timeout=25)
    key.unlink()
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    with (work / "server.log").open("w") as log:
        proc = sp.Popen([server / "bin/postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                         "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap"],
                        env=env, stdout=log, stderr=log)
        try:
            end = time.monotonic() + 10
            while time.monotonic() < end and proc.poll() is None:
                pidfile = data / "postmaster.pid"
                lines = pidfile.read_text().splitlines() if pidfile.exists() else []
                if (len(lines) >= 8 and lines[0] == str(proc.pid)
                        and lines[3] == str(port) and lines[7].strip() == "ready"):
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("isolated PostgreSQL did not become ready")
            print(f"INBOX loopback PostgreSQL pid={proc.pid} port={port}", flush=True)
            replay(work, cp, port, password)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=8)
                except sp.TimeoutExpired:
                    proc.send_signal(signal.SIGQUIT)
                    proc.wait(timeout=8)


def interrupted(*_):
    raise SystemExit("interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
