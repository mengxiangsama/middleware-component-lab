#!/usr/bin/env python3
"""Use only an isolated MySQL instance initialized by this test."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date
import os
from pathlib import Path
from queue import Queue
import secrets
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pymysql


DDL = (
    """CREATE TABLE account (
        promoter VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
        pending BIGINT NOT NULL CHECK (pending >= 0),
        withdrawable BIGINT NOT NULL CHECK (withdrawable >= 0)
    ) ENGINE=InnoDB""",
    """CREATE TABLE posting (
        promoter VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        kind VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        ref VARBINARY(64) NOT NULL,
        input_minor BIGINT NOT NULL CHECK (input_minor > 0),
        rate_bps INT NOT NULL CHECK (rate_bps BETWEEN 0 AND 10000),
        day_on DATE NOT NULL,
        PRIMARY KEY(promoter, kind, ref),
        FOREIGN KEY (promoter) REFERENCES account (promoter),
        CHECK (kind IN ('EARN', 'RELEASE'))
    ) ENGINE=InnoDB""",
    """CREATE TABLE ledger (
        promoter VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        kind VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        ref VARBINARY(64) NOT NULL,
        leg VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        before_minor BIGINT NOT NULL CHECK (before_minor >= 0),
        after_minor BIGINT NOT NULL CHECK (after_minor >= 0),
        PRIMARY KEY(promoter, kind, ref, leg),
        FOREIGN KEY (promoter, kind, ref) REFERENCES posting (promoter, kind, ref),
        CHECK (leg IN ('pending', 'withdrawable'))
    ) ENGINE=InnoDB""",
)


@contextmanager
def tx(conn):
    conn.begin()
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def execute(conn, sql, args=None):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall() if cur.description else ()


class InterruptedSettlement(Exception):
    pass


def post(conn, promoter, kind, ref, cents, rate_bps, day_on, *, fail=False):
    if (kind not in ("EARN", "RELEASE") or not isinstance(ref, bytes) or not 0 < len(ref) <= 64
            or type(cents) is not int or cents <= 0 or type(rate_bps) is not int
            or not 0 <= rate_bps <= 10_000 or (kind == "RELEASE" and rate_bps != 0)):
        raise ValueError("invalid posting")
    key = (promoter, kind, ref)
    payload = (cents, rate_bps, day_on)
    # All writers for this account lock in the same order: account, then posting, then legs.
    rows = execute(conn, "SELECT pending,withdrawable FROM account WHERE promoter=%s FOR UPDATE",
                   (promoter,))
    if not rows:
        raise ValueError("unknown account")
    pending, available = rows[0]
    try:
        execute(conn, "INSERT INTO posting VALUES (%s,%s,%s,%s,%s,%s)", (*key, *payload))
    except pymysql.err.IntegrityError as error:
        if error.args[0] != 1062:
            raise
        prior = execute(conn, """
            SELECT input_minor,rate_bps,day_on FROM posting
            WHERE promoter=%s AND kind=%s AND ref=%s FOR UPDATE
        """, key)
        if len(prior) != 1:
            raise
        return "duplicate" if prior[0] == payload else "payload-conflict"

    def leg(name, before, after):
        execute(conn, "INSERT INTO ledger VALUES (%s,%s,%s,%s,%s,%s)", (*key, name, before, after))

    if kind == "EARN":
        new_pending = pending + cents * rate_bps // 10_000
        leg("pending", pending, new_pending)
        execute(conn, "UPDATE account SET pending=%s WHERE promoter=%s", (new_pending, promoter))
    else:
        if pending < cents:
            raise ValueError("insufficient pending")
        leg("pending", pending, pending - cents)
        execute(conn, "UPDATE account SET pending=%s WHERE promoter=%s", (pending - cents, promoter))
        if fail:
            raise InterruptedSettlement()
        leg("withdrawable", available, available + cents)
        execute(conn, "UPDATE account SET withdrawable=%s WHERE promoter=%s", (available + cents, promoter))
    return "posted"


def run(config, data):
    with closing(pymysql.connect(**config)) as obs:
        version, product, directory = execute(obs, "SELECT VERSION(),@@version_comment,@@datadir")[0]
        assert version == "8.0.46" and "MySQL Community" in product and Path(directory) == data
        assert execute(obs, "SELECT @@transaction_isolation,@@socket,@@bind_address") == (
            ("REPEATABLE-READ", "", "127.0.0.1"),)
        assert execute(obs, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(obs, "CREATE DATABASE lab")
        execute(obs, "USE lab")
        for stmt in DDL:
            execute(obs, stmt)
        assert execute(obs, "SELECT DISTINCT ENGINE FROM information_schema.tables WHERE TABLE_SCHEMA='lab'") == (
            ("InnoDB",),)
        execute(obs, "INSERT INTO account VALUES ('demo',0,0),('race',2,0)")
        cfg = dict(config, database="lab")
        day = date(2026, 12, 8)
        a = ("demo", "EARN", b"p-a", 199, 100, day)
        b = ("demo", "EARN", b"p-b", 199, 100, day)
        release = ("demo", "RELEASE", b"p-a", 2, 0, day)

        def snap(who):
            return execute(obs, """
                SELECT pending,withdrawable,
                       (SELECT COUNT(*) FROM posting p WHERE p.promoter=a.promoter AND p.kind='RELEASE'),
                       (SELECT COUNT(*) FROM ledger l WHERE l.promoter=a.promoter AND l.kind='RELEASE')
                FROM account a WHERE promoter=%s
            """, (who,))[0]

        with closing(pymysql.connect(**cfg)) as first:
            with tx(first):
                assert [post(first, *x) for x in (a, a, b)] == ["posted", "duplicate", "posted"]
            assert snap("demo") == (2, 0, 0, 0)
            try:
                with tx(first):
                    post(first, *release, fail=True)
            except InterruptedSettlement:
                pass
            else:
                raise AssertionError("missing rollback injection")
            assert snap("demo") == (2, 0, 0, 0)

        def compete(first_args, second_args, before, after, expected):
            pid = Queue()

            def contender():
                with closing(pymysql.connect(**cfg)) as other:
                    execute(other, "SET SESSION innodb_lock_wait_timeout=8")
                    try:
                        with tx(other):
                            pid.put(execute(other, "SELECT CONNECTION_ID()")[0][0])
                            return post(other, *second_args)
                    except ValueError as exc:
                        return str(exc)

            with ThreadPoolExecutor(max_workers=1) as threads:
                with closing(pymysql.connect(**cfg)) as writer:
                    with tx(writer):
                        assert post(writer, *first_args) == "posted"
                        writer_id = execute(writer, "SELECT CONNECTION_ID()")[0][0]
                        pending = threads.submit(contender)
                        other_id = pid.get(timeout=4)
                        deadline = time.monotonic() + 5
                        while not execute(obs, """
                            SELECT 1 FROM performance_schema.data_lock_waits w
                            JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                            WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                        """, (other_id, writer_id)):
                            if pending.done() or time.monotonic() > deadline:
                                raise AssertionError("no observed InnoDB wait")
                            time.sleep(0.03)
                        assert snap(first_args[0]) == before
                    assert pending.result(timeout=5) == expected
            assert snap(first_args[0]) == after

        compete(release, release, (2, 0, 0, 0), (0, 2, 1, 2), "duplicate")
        compete(("race", "RELEASE", b"x", 2, 0, day), ("race", "RELEASE", b"y", 2, 0, day),
                (2, 0, 0, 0), (0, 2, 1, 2), "insufficient pending")
        with closing(pymysql.connect(**cfg)) as writer, tx(writer):
            assert post(writer, "demo", "RELEASE", b"p-a", 1, 0, day) == "payload-conflict"
        assert snap("demo") == (0, 2, 1, 2)
        assert execute(obs, """
            SELECT leg,before_minor,after_minor FROM ledger
            WHERE promoter='demo' AND kind='RELEASE' ORDER BY leg
        """) == (("pending", 2, 0), ("withdrawable", 0, 2))
        assert execute(obs, """
            SELECT SUM(after_minor-before_minor) FROM ledger JOIN posting USING(promoter,kind,ref)
            WHERE promoter='demo' AND kind='EARN' AND leg='pending'
                  AND day_on >= '2026-12-01' AND day_on < '2027-01-01'
        """)[0][0] == 2
        assert (199 + 199) * 100 // 10_000 == 3
    print(f"MySQL {version} {product}; InnoDB; rollback 2/0, "
          "blocked duplicate and competing release; committed 0/2 (two legs); "
          "modified payload rejected; monthly earnings 2, not 3")


def main(server, base, lib, *, exercise=run):
    with TemporaryDirectory(prefix="mysql-commission-") as directory:
        root = Path(directory)
        data = root / "data"
        data.mkdir()
        env = dict(os.environ, LD_LIBRARY_PATH=str(lib))
        with closing(socket.socket()) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        password = secrets.token_hex(24)
        with open(root / "init.sql", "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            f.write(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{password}';\n")
        messages = base / ("share" if sys.platform == "darwin" else "share/mysql-8.0")
        common = [str(server), "--no-defaults", f"--basedir={base}", f"--datadir={data}",
                  "--innodb-use-native-aio=OFF", "--mysqlx=OFF", "--secure-file-priv=NULL",
                  f"--lc-messages-dir={messages}"]
        with (root / "server.log").open("w+") as log:
            proc = None
            try:
                subprocess.run(common + ["--initialize-insecure"], check=True,
                               stdout=log, stderr=log, env=env, timeout=45)
                proc = subprocess.Popen(common + ["--bind-address=127.0.0.1", f"--port={port}",
                                        "--socket=", "--performance-schema=ON",
                                        f"--pid-file={root/'server.pid'}",
                                        f"--init-file={root/'init.sql'}"],
                                        env=env, stdout=log, stderr=log)
                cfg = dict(host="127.0.0.1", port=port, user="root", password=password,
                           ssl_ca=str(data / "ca.pem"), ssl_verify_cert=True, connect_timeout=2, read_timeout=10,
                           write_timeout=10, autocommit=True)
                until = time.monotonic() + 18
                while proc.poll() is None and time.monotonic() < until:
                    try:
                        with closing(pymysql.connect(**cfg)):
                            break
                    except (pymysql.err.OperationalError, OSError):
                        time.sleep(0.1)
                else:
                    raise RuntimeError("isolated MySQL did not start")
                (root / "init.sql").unlink()
                exercise(cfg, data)
            except Exception:
                log.seek(0)
                # No user data is in this lab. Do not log the bootstrap password.
                print(log.read()[-4000:].replace(password, "<redacted>"), file=sys.stderr)
                raise
            finally:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
    assert not root.exists()
    print("temporary instance removed")


def interrupt(*_):
    raise SystemExit("interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]))
