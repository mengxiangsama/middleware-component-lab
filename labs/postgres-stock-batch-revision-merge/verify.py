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
    with (psycopg.connect(**config, autocommit=True) as writer,
          psycopg.connect(**config, autocommit=True) as reader):
        assert Path(value(writer, "SHOW data_directory")).resolve() == data.resolve()
        version = value(writer, "SHOW server_version")
        assert version.startswith("17.8"), version
        writer.execute("""CREATE TABLE stock(
            warehouse text, sku text, revision integer NOT NULL, units integer NOT NULL CHECK (units >= 0),
            PRIMARY KEY (warehouse, sku))""")
        writer.execute("INSERT INTO stock VALUES ('E', '000042', 11, 1)")
        writer.execute("""CREATE TEMP TABLE incoming(
            warehouse text NOT NULL, sku text NOT NULL, revision integer NOT NULL,
            units integer NOT NULL CHECK (units >= 0))""")

        def stage(*rows):
            with writer.transaction():
                writer.execute("TRUNCATE incoming")
                with writer.cursor() as cur:
                    cur.executemany("INSERT INTO incoming VALUES (%s,%s,%s,%s)", rows)

        def state():
            return reader.execute("SELECT * FROM stock ORDER BY warehouse, sku").fetchall()

        direct = """INSERT INTO stock SELECT * FROM incoming
                    ON CONFLICT (warehouse, sku) DO UPDATE
                    SET revision=excluded.revision, units=excluded.units"""
        stage(("E", "000042", 12, 2), ("E", "000042", 13, 7), ("W", "000042", 8, 5),
              ("E", "000042", 13, 7))
        prior = [("E", "000042", 11, 1)]
        sqlstate("21000", lambda: writer.execute(direct))
        assert state() == prior
        print("raw_batch=21000 committed_unchanged=E:11/1")

        merge = """WITH chosen AS (
            SELECT DISTINCT ON (warehouse, sku) warehouse, sku, revision, units
            FROM incoming ORDER BY warehouse, sku, revision DESC
        )
        INSERT INTO stock (warehouse, sku, revision, units)
SELECT warehouse, sku, revision, units FROM chosen
        ON CONFLICT (warehouse, sku) DO UPDATE
        SET revision=excluded.revision, units=excluded.units
        WHERE excluded.revision > stock.revision
        RETURNING warehouse, sku, revision, units"""

        def apply():
            with writer.transaction():
                inconsistent = value(writer, """SELECT EXISTS (
                    SELECT 1 FROM incoming GROUP BY warehouse, sku, revision
                      HAVING min(units) <> max(units)
                    UNION ALL
                    SELECT 1 FROM incoming i JOIN stock s USING (warehouse, sku, revision)
                      WHERE i.units <> s.units
                )""")
                if inconsistent:
                    raise ValueError("conflicting units for the same revision")
                return sorted(writer.execute(merge).fetchall())

        resolved = [("E", "000042", 13, 7), ("W", "000042", 8, 5)]
        assert apply() == resolved
        assert state() == resolved
        assert apply() == []
        stage(("E", "000042", 12, 2))
        assert apply() == []
        assert state() == resolved

        def conflict():
            try:
                apply()
            except ValueError as error:
                assert str(error) == "conflicting units for the same revision"
            else:
                raise AssertionError("inconsistent revision accepted")
            assert state() == resolved

        stage(("E", "000042", 14, 8), ("E", "000042", 14, 9), ("W", "000042", 9, 6))
        conflict()
        stage(("E", "000042", 13, 8))
        conflict()
        print(f"postgres={version} psycopg={psycopg.__version__} resolved=E:13/7,W:8/5")
        print("replay=0 stale=0 same_revision_conflict=REJECTED committed_rows_unchanged")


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
