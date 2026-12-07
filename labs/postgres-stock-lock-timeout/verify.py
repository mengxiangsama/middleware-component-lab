from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

import psycopg


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)


def value(conn, query):
    return conn.execute(query).fetchone()[0]


def sqlstate(expected, operation):
    try:
        operation()
    except psycopg.Error as error:
        assert error.sqlstate == expected, (error.sqlstate, expected)
    else:
        raise AssertionError(f"expected SQLSTATE {expected}")


def verify(port, data, password):
    config = dict(host="127.0.0.1", port=port, user="lab", password=password,
                  dbname="postgres", connect_timeout=3)
    with ExitStack() as stack:
        observer = stack.enter_context(psycopg.connect(**config, autocommit=True))
        assert Path(value(observer, "SHOW data_directory")).resolve() == data.resolve()
        version = value(observer, "SHOW server_version")
        assert version.startswith("17.8"), version
        observer.execute("CREATE TABLE stock(sku TEXT PRIMARY KEY, units INTEGER NOT NULL)")
        observer.execute("INSERT INTO stock VALUES ('SKU-21',10)")
        observer.execute("CREATE TABLE applied(operation TEXT PRIMARY KEY)")
        locker = stack.enter_context(psycopg.connect(**config))
        worker = stack.enter_context(psycopg.connect(**config))
        baseline = value(worker, "SHOW lock_timeout")
        worker.rollback()
        assert locker.execute("UPDATE stock SET units=units-3 WHERE sku='SKU-21'").rowcount == 1
        worker.execute("SET LOCAL lock_timeout = '120ms'")
        worker.execute("SET LOCAL statement_timeout = '1500ms'")
        worker.execute("INSERT INTO applied VALUES ('export-42')")
        sqlstate("55P03", lambda: worker.execute("UPDATE stock SET units=units-2 WHERE sku='SKU-21'"))
        sqlstate("25P02", lambda: worker.execute("SELECT 1"))
        worker.rollback()
        assert value(observer, "SELECT units FROM stock") == 10
        assert value(observer, "SELECT count(*) FROM applied") == 0
        assert value(worker, "SHOW lock_timeout") == baseline
        worker.rollback()
        locker.commit()
        assert value(observer, "SELECT units FROM stock") == 7

        worker.execute("SET LOCAL statement_timeout = '80ms'")
        sqlstate("57014", lambda: worker.execute("SELECT pg_sleep(0.25)"))
        worker.rollback()

        # Retry the whole operation in a fresh transaction, not just the failed UPDATE.
        worker.execute("SET LOCAL lock_timeout = '120ms'")
        final = value(worker, "UPDATE stock SET units=units-2 WHERE sku='SKU-21' AND units >= 2 RETURNING units")
        assert final == 5
        worker.execute("INSERT INTO applied VALUES ('export-42')")
        assert value(observer, "SELECT units FROM stock") == 7
        worker.commit()
        assert value(observer, "SELECT units FROM stock") == 5
        assert value(observer, "SELECT count(*) FROM applied") == 1
        print(f"PASS PostgreSQL {version}, psycopg {psycopg.__version__}: "
              "55P03 row lock, 25P02 until rollback, 57014 statement timeout; stock 10→7→5, audit=1")


def boot(bin_root, root):
    data = root / "data"
    log = root / "postgres.log"
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = str(bin_root / "lib") + (
        ":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    password = secrets.token_urlsafe(24)
    pwfile = root / "pg-password"
    with open(pwfile, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
        out.write(password + "\n")
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    subprocess.run([bin_root / "bin/initdb", "-D", data, "--auth-local=trust", "--auth-host=scram-sha-256",
                    "--pwfile", pwfile, "-U", "lab", "--no-locale", "--encoding=UTF8"],
                   env=env, check=True, stdout=subprocess.DEVNULL, timeout=23)
    pwfile.unlink()
    with log.open("w") as out:
        proc = subprocess.Popen([bin_root / "bin/postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                                 "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap"],
                                env=env, stdout=out, stderr=out)
        try:
            limit = time.monotonic() + 13
            while time.monotonic() < limit and proc.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                        break
                except OSError:
                    time.sleep(0.10)
            else:
                raise RuntimeError("isolated PostgreSQL did not start")
            verify(port, data, password)
        except Exception:
            print(log.read_text(), file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)  # PostgreSQL fast shutdown, only our server.
                try:
                    proc.wait(timeout=7)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)


if __name__ == "__main__":
    boot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
