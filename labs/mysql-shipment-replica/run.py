"""Two actual MySQL 8.0 servers; synthetic address aliases only."""
import os
from contextlib import ExitStack, closing
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

import pymysql
from verify import interrupt


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(3)


def uri_ports():
    with closing(socket.socket()) as a, closing(socket.socket()) as b:
        for sock in (a,b):
            sock.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


def mysql(stack, server, base, lib, root, name, sid, port):
    root = root / name
    root.mkdir(mode=0o700)
    data = root / "data"
    data.mkdir(mode=0o700)
    env = dict(os.environ, LD_LIBRARY_PATH=str(lib))
    password = secrets.token_hex(24)
    init = root / "init.sql"
    init.touch(mode=0o600)
    init.write_text(f"SET SESSION sql_log_bin=0;\nALTER USER 'root'@'localhost' IDENTIFIED BY '{password}';\n")
    opts = [str(server), "--no-defaults", f"--basedir={base}", f"--datadir={data}", "--mysqlx=OFF",
            "--innodb-use-native-aio=OFF", "--secure-file-priv=NULL",
            f"--lc-messages-dir={base/'share/mysql-8.0'}"]
    log = stack.enter_context((root/"server.log").open("w+"))
    subprocess.run(opts + ["--initialize-insecure"], env=env, stdout=log, stderr=log, check=True, timeout=30)
    proc = subprocess.Popen(opts + ["--bind-address=127.0.0.1", f"--port={port}", "--socket=",
                            f"--server-id={sid}", "--log-bin=binlog", "--binlog-format=ROW",
                            "--gtid-mode=ON", "--enforce-gtid-consistency=ON", "--skip-replica-start",
                            f"--pid-file={root/'server.pid'}", f"--init-file={init}"],
                            env=env, stdout=log, stderr=log)
    stack.callback(stop,proc)
    cfg = dict(host="127.0.0.1", port=port, user="root", password=password,
               ssl_ca=str(data/"ca.pem"), ssl_verify_cert=True, connect_timeout=2,
               read_timeout=8, write_timeout=8, autocommit=True)
    until = time.monotonic()+16
    while proc.poll() is None and time.monotonic()<until:
        try:
            with closing(pymysql.connect(**cfg)):
                init.unlink()
                return cfg, data/"ca.pem"
        except (pymysql.err.OperationalError, OSError):
            time.sleep(.12)
    log.seek(0)
    raise RuntimeError(log.read()[-2000:].replace(password,"<redacted>"))


def q(conn, statement, *args):
    with conn.cursor() as c:
        c.execute(statement, args if args else None)
        return c.fetchall()


def val(conn, statement, *args):
    return q(conn, statement, *args)[0][0]


def visible(conn):
    return q(conn,"SELECT rev,address_alias FROM lab.shipment WHERE id=1")[0]


def read_at_least(replica, primary, rev):
    observed = visible(replica)
    if observed[0] >= rev:
        return "replica", observed
    observed = visible(primary)
    if observed[0] < rev:
        return "unavailable", None
    return "primary", observed


def assert_received(replica, gtid):
    until = time.monotonic()+6
    while time.monotonic() < until:
        if val(replica,"SELECT GTID_SUBSET(%s,RECEIVED_TRANSACTION_SET) "
               "FROM performance_schema.replication_connection_status WHERE CHANNEL_NAME=''",gtid) == 1:
            return
        time.sleep(.05)
    raise AssertionError("receiver did not retrieve the commit")


def exercise(stack, primary_cfg, replica_cfg, ca):
    def open_conn(cfg):
        return stack.enter_context(closing(pymysql.connect(**cfg)))
    p, r = open_conn(primary_cfg), open_conn(replica_cfg)
    assert val(p,"SELECT VERSION()") == val(r,"SELECT VERSION()") == "8.0.46"
    password = secrets.token_hex(16)
    q(p,"CREATE USER 'lab_replica'@'localhost' IDENTIFIED BY %s REQUIRE SSL",password)
    q(p,"GRANT REPLICATION SLAVE ON *.* TO 'lab_replica'@'localhost'")
    q(p,"CREATE DATABASE lab")
    q(p,"CREATE TABLE lab.shipment (id INT PRIMARY KEY, rev INT NOT NULL, address_alias VARCHAR(20) NOT NULL) ENGINE=InnoDB")
    q(p,"INSERT INTO lab.shipment VALUES (1,1,'WAREHOUSE-A')")
    q(r,"CHANGE REPLICATION SOURCE TO SOURCE_HOST='127.0.0.1', SOURCE_PORT=%s, "
        "SOURCE_USER='lab_replica', SOURCE_PASSWORD=%s, SOURCE_AUTO_POSITION=1, "
        "SOURCE_SSL=1, SOURCE_SSL_CA=%s",primary_cfg["port"], password, str(ca))
    q(r,"START REPLICA")
    initial = val(p,"SELECT @@GLOBAL.gtid_executed")
    assert val(r,"SELECT WAIT_FOR_EXECUTED_GTID_SET(%s,6)",initial) == 0
    assert visible(r) == (1,"WAREHOUSE-A")
    q(r,"STOP REPLICA SQL_THREAD")
    q(p,"UPDATE lab.shipment SET rev=2,address_alias='WAREHOUSE-B' WHERE id=1 AND rev=1")
    assert visible(p) == (2,"WAREHOUSE-B")
    gtid = val(p,"SELECT GTID_SUBTRACT(@@GLOBAL.gtid_executed,%s)",initial)
    assert gtid and "," not in gtid and "-" not in gtid.split(":")[1]
    assert_received(r,gtid)
    assert val(r,"SELECT WAIT_FOR_EXECUTED_GTID_SET(%s,1)",gtid) == 1
    assert visible(r) == (1,"WAREHOUSE-A")
    assert read_at_least(r,p,2) == ("primary",(2,"WAREHOUSE-B"))
    assert read_at_least(r,p,3) == ("unavailable",None)
    print("I/O received rev=2; apply paused: GTID wait=1, replica=A/1, primary fallback=B/2")

    pooled = open_conn(replica_cfg)
    q(pooled,"SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    pooled.begin()
    assert visible(pooled) == (1,"WAREHOUSE-A")
    q(r,"START REPLICA SQL_THREAD")
    assert val(pooled,"SELECT WAIT_FOR_EXECUTED_GTID_SET(%s,6)",gtid) == 0
    assert visible(pooled) == (1,"WAREHOUSE-A")
    pooled.rollback()
    assert read_at_least(pooled,p,2) == ("replica",(2,"WAREHOUSE-B"))
    print("applier caught up: wait=0, existing RR read still A/1; fresh read=B/2")
    q(r,"STOP REPLICA")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    server, base, lib, work = map(Path, sys.argv[1:])
    with ExitStack() as stack:
        ports = uri_ports()
        pcfg, ca = mysql(stack,server,base,lib,work,"primary",101,ports[0])
        rcfg, _ = mysql(stack,server,base,lib,work,"replica",102,ports[1])
        exercise(stack,pcfg,rcfg,ca)
    print("MySQL 8.0.46 primary/replica acceptance passed")
