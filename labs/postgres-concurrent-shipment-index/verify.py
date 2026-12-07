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
    with psycopg.connect(**config, autocommit=True) as db:
        assert Path(value(db, "SHOW data_directory")).resolve() == data.resolve()
        version = value(db, "SHOW server_version")
        assert version.startswith("17.8"), version
        db.execute("CREATE SCHEMA shop")
        db.execute("""CREATE TABLE shop.shipment(
                       record_id int PRIMARY KEY, merchant text NOT NULL, shipment_id text NOT NULL)""")
        db.execute("""INSERT INTO shop.shipment VALUES
                   (1,'M1','000021'), (2,'M1','000021'), (3,'M2','000021')""")
        query = """SELECT indisvalid, indisready FROM pg_index
                    WHERE indexrelid = to_regclass('shop.ux_shipment_merchant_no')"""
        ddl = """CREATE UNIQUE INDEX CONCURRENTLY {option} ux_shipment_merchant_no
                 ON shop.shipment (merchant,shipment_id)"""

        sqlstate("23505", lambda: db.execute(ddl.format(option="")))
        after_failure = db.execute(query).fetchone()
        assert after_failure is not None and after_failure[0] is False, after_failure
        db.execute(ddl.format(option="IF NOT EXISTS"))
        unchanged = db.execute(query).fetchone()
        assert unchanged == after_failure, unchanged
        duplicates = db.execute("""SELECT merchant,shipment_id,count(*) FROM shop.shipment
                                   GROUP BY merchant,shipment_id HAVING count(*)>1""").fetchall()
        assert duplicates == [('M1','000021',2)], duplicates

        # This one row is a known synthetic duplicate. Real data requires an approved reconciliation.
        assert db.execute("DELETE FROM shop.shipment WHERE record_id=2").rowcount == 1
        db.execute("DROP INDEX CONCURRENTLY shop.ux_shipment_merchant_no")
        assert db.execute(query).fetchone() is None
        db.execute(ddl.format(option=""))
        assert db.execute(query).fetchone() == (True, True)
        sqlstate("23505", lambda: db.execute("INSERT INTO shop.shipment VALUES (4,'M1','000021')"))
        db.execute("INSERT INTO shop.shipment VALUES (5,'M3','000021')")
        rows = db.execute("SELECT merchant,shipment_id FROM shop.shipment ORDER BY merchant").fetchall()
        assert rows == [('M1','000021'),('M2','000021'),('M3','000021')], rows
        print(f"PASS PostgreSQL {version}, psycopg {psycopg.__version__}: "
              f"failed catalog={after_failure}; IF NOT EXISTS unchanged; rebuild valid, merchant scope confirmed")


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
