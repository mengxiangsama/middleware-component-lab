#!/usr/bin/env python3
from contextlib import closing
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
import sys

import psycopg

def run(config, data):
    with psycopg.connect(**config, autocommit=True) as setup:
        assert Path(setup.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = setup.execute("SHOW server_version").fetchone()[0]
        assert setup.info.server_version == 170008, version
        setup.execute("CREATE TABLE batches(id text PRIMARY KEY, posted int NOT NULL)")
        setup.execute("INSERT INTO batches VALUES ('step-only',0),('transaction-budget',0)")

    # Each command is within 1s but the complete transaction spans over 1.1s.
    with psycopg.connect(**config, autocommit=True) as old:
        begin = time.monotonic()
        with old.transaction():
            old.execute("SET LOCAL statement_timeout='1s'")
            old.execute("UPDATE batches SET posted=1 WHERE id='step-only'")
            old.execute("SELECT pg_sleep(0.65)")
            old.execute("SELECT pg_sleep(0.65)")
        assert time.monotonic() - begin >= 1.2

    failure = None
    with psycopg.connect(**config, autocommit=True) as bounded:
        phase = "first_step"
        try:
            with bounded.transaction():
                bounded.execute("SET LOCAL statement_timeout='1s'")
                bounded.execute("SET LOCAL transaction_timeout='1100ms'")
                bounded.execute("UPDATE batches SET posted=1 WHERE id='transaction-budget'")
                bounded.execute("SELECT pg_sleep(0.65)")
                phase = "second_step"
                bounded.execute("SELECT pg_sleep(0.65)")
                phase = "commit"
        except psycopg.Error as error:
            failure = error.sqlstate
            assert failure == "25P04" and phase == "second_step" and bounded.closed, (
                failure, phase, bounded.closed, str(error)
            )
        else:
            raise AssertionError("transaction with 1100ms budget unexpectedly committed")

    with psycopg.connect(**config) as reader:
        committed = dict(reader.execute("SELECT id,posted FROM batches"))
        assert committed == {"step-only": 1, "transaction-budget": 0}, committed
    print(f"PostgreSQL {version}; psycopg {psycopg.__version__}; statement_only=committed; "
          f"transaction_budget={failure}/connection_closed; committed={committed}")

def main(bin_root):
    with TemporaryDirectory(prefix="postgres-txn-budget-") as tmp:
        root = Path(tmp)
        data = root / "data"
        pwfile = root / "password"
        password = secrets.token_urlsafe(24)
        with open(pwfile, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            out.write(password + "\n")
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = str(bin_root / "lib")
        subprocess.run([bin_root / "bin/initdb", "-D", data, "--auth-local=trust",
                        "--auth-host=scram-sha-256", "--pwfile", pwfile, "-U", "lab",
                        "--no-locale", "--encoding=UTF8"],
                       env=env, check=True, stdout=subprocess.DEVNULL, timeout=20)
        pwfile.unlink()
        with closing(socket.socket()) as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        with (root / "postgres.log").open("w+") as log:
            args = [bin_root / "bin/postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                    "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap"]
            proc = subprocess.Popen(args, env=env, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                            break
                    except OSError:
                        time.sleep(0.07)
                else:
                    raise RuntimeError("local isolated PostgreSQL did not start")
                run(dict(host="127.0.0.1", port=port, dbname="postgres", user="lab",
                         password=password, connect_timeout=3), data)
            except Exception:
                log.seek(0)
                print(log.read()[-3000:], file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
    print(f"temp_removed={not root.exists()}")

def stop(*_):
    raise SystemExit("interrupted")

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    main(Path(sys.argv[1]).resolve())
