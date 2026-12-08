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
from psycopg import sql

def run(config, data):
    with psycopg.connect(**config, autocommit=True) as writer:
        assert Path(writer.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        version = writer.execute("SHOW server_version").fetchone()[0]
        assert writer.info.server_version == 170008, version
        writer.execute("CREATE TABLE loose(carrier text, warehouse text, quota int, UNIQUE(carrier,warehouse))")
        writer.execute("CREATE TABLE guarded(carrier text NOT NULL, warehouse text, quota int NOT NULL, "
                       "UNIQUE NULLS NOT DISTINCT (carrier,warehouse))")

        def upsert(table, carrier, warehouse, quota):
            q = sql.SQL("INSERT INTO {} VALUES(%s,%s,%s) ON CONFLICT(carrier,warehouse) "
                        "DO UPDATE SET quota=EXCLUDED.quota").format(sql.Identifier(table))
            writer.execute(q, (carrier, warehouse, quota))

        for table in ("loose", "guarded"):
            upsert(table, "carrier-a", None, 12)
            upsert(table, "carrier-a", None, 18)
            upsert(table, "carrier-a", "east", 4)
            upsert(table, "carrier-a", "east", 6)
            upsert(table, "carrier-b", None, 5)

        try:
            writer.execute("INSERT INTO guarded VALUES('carrier-a',NULL,23)")
        except psycopg.errors.UniqueViolation as error:
            assert error.sqlstate == "23505"
        else:
            raise AssertionError("second default survived unique constraint")

    with psycopg.connect(**config) as reader:
        duplicates = reader.execute(
            "SELECT quota FROM loose WHERE carrier='carrier-a' AND warehouse IS NULL ORDER BY quota"
        ).fetchall()
        assert duplicates == [(12,), (18,)], duplicates
        fixed = reader.execute(
            "SELECT carrier,warehouse,quota FROM guarded ORDER BY carrier,warehouse NULLS FIRST"
        ).fetchall()
        assert fixed == [("carrier-a", None, 18), ("carrier-a", "east", 6),
                         ("carrier-b", None, 5)], fixed
    print(f"PostgreSQL {version}; psycopg {psycopg.__version__}; defaults_without={duplicates}; "
          f"guarded={fixed}; ordinary_duplicate=23505")

def main(bin_root):
    with TemporaryDirectory(prefix="postgres-carrier-default-") as tmp:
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
