from contextlib import ExitStack
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import psycopg


def monitor(bin_root, root):
    data = root / "data"
    log = root / "postgres.log"
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = str(bin_root / "lib") + (
        ":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    subprocess.run([bin_root / "bin/initdb", "-D", data, "-A", "trust", "-U", "lab",
                    "--no-locale", "--encoding=UTF8"], env=env, check=True,
                   stdout=subprocess.DEVNULL, timeout=23)
    with log.open("w") as out:
        proc = subprocess.Popen([bin_root / "bin/postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                                 "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap"],
                                env=env, stdout=out, stderr=out)
        try:
            limit = time.monotonic() + 13
            while time.monotonic() < limit:
                if proc.poll() is not None:
                    raise RuntimeError("isolated PostgreSQL stopped")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.25):
                        break
                except OSError:
                    time.sleep(.10)
            else:
                raise RuntimeError("PostgreSQL did not listen")
            verify(port, data)
        except Exception:
            print(log.read_text(), file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=7)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)


def value(conn, query, args=()):
    return conn.execute(query, args).fetchone()[0]


def verify(port, data):
    config = dict(host="127.0.0.1", port=port, user="lab", dbname="postgres", connect_timeout=3)
    key = (20261205, 42)
    other = (20261205, 43)
    with ExitStack() as stack:
        observer = stack.enter_context(psycopg.connect(**config, autocommit=True))
        assert Path(value(observer, "SHOW data_directory")).resolve() == data.resolve()
        version = value(observer, "SHOW server_version")
        assert version.startswith("17.8"), version
        observer.execute("CREATE TABLE report(day INT, warehouse INT, worker TEXT, PRIMARY KEY(day,warehouse))")
        a = psycopg.connect(**config)
        stack.callback(a.close)
        b = stack.enter_context(psycopg.connect(**config))
        txn = "SELECT pg_try_advisory_xact_lock(%s,%s)"
        assert value(a, txn, key)
        assert not value(b, txn, key)
        assert value(b, txn, other)
        b.commit()
        a.execute("INSERT INTO report VALUES (%s,%s,'a')", key)
        assert value(observer, "SELECT count(*) FROM report") == 0
        a.commit()
        assert value(observer, "SELECT count(*) FROM report") == 1
        assert value(b, txn, key)
        assert b.execute("INSERT INTO report VALUES (%s,%s,'b') ON CONFLICT DO NOTHING", key).rowcount == 0
        b.rollback()
        assert value(observer, "SELECT worker FROM report") == "a"
        assert value(a, "SELECT pg_try_advisory_lock(%s,%s)", key)
        a.commit()
        assert not value(b, txn, key)
        b.rollback()
        a.close()
        assert value(b, txn, key)
        b.commit()
        print(f"PostgreSQL {version}: xact lock released on commit; different warehouse proceeded")
        print("session lock survived commit, released on disconnect; unique daily business key prevented reinsert")


if __name__ == "__main__":
    monitor(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
