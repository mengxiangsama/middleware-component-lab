"""Only use the disposable MySQL listener and its generated CA."""
from contextlib import closing
from pathlib import Path
import os
import shutil
import signal
import subprocess
import sys

import pymysql
from verify import execute as sql, interrupt, main

HERE = Path(__file__).resolve().parent


def recover(cfg, java, env):
    def check(phase, code, boxes, work, audits):
        result = subprocess.run([*java, "AuditRecovery", phase], env=env, timeout=35)
        assert result.returncode == code, (phase, result.returncode)
        # Fresh connection outside every JVM, including the two abrupt exits.
        with closing(pymysql.connect(**cfg, database="box_tx_lab")) as db:
            actual = sql(db, """SELECT b.id,b.revision,g.gift FROM box_config b
                                LEFT JOIN gift_link g ON g.box_id=b.id ORDER BY b.id""")
            assert actual == boxes, actual
            assert sql(db, """SELECT box_id,revision,gift,state FROM audit_work
                              ORDER BY box_id,revision""") == work
            assert sql(db, """SELECT box_id,revision,gift FROM publication_audit
                              ORDER BY box_id,revision""") == audits
            by_key = {(box, rev): gift for box, rev, gift in audits}
            pairs = tuple((*row, by_key.get(row[:2])) for row in work)
            assert sql(db, (HERE / "audit-check.sql").read_text(encoding="utf-8")) == pairs

    unchanged = ((2, 1, "old-2"), (3, 1, "old-3"))
    v2, v3 = (1, 2, "jade"), (1, 3, "amber")
    pending, done = v2 + ("PENDING",), v3 + ("DONE",)
    check("crash", 41, (v2, *unchanged), (pending,), ())
    print("PASS AFTER_COMMIT exit=41: v2 jade pending, 0 audits; rolled back box 2 stays v1")
    check("parallel", 0, (v3, *unchanged), (pending, done), (v3,))
    with closing(pymysql.connect(**cfg, database="box_tx_lab")) as db:
        # Negative control: joining only on box ID would put today's gift on a past revision.
        assert sql(db, """SELECT w.revision,w.gift,b.revision,g.gift
                          FROM audit_work w JOIN box_config b ON b.id=w.box_id
                          JOIN gift_link g ON g.box_id=w.box_id
                          WHERE w.state='PENDING'""") == ((2, "jade", 3, "amber"),)
    print("PASS pending v2=jade, joining to current gives v3=amber; only amber audited")
    finished = (v2 + ("DONE",), done)
    check("retry", 42, (v3, *unchanged), finished, (v2, v3))
    print("PASS retry exit=42: active=v3 amber, audit v2 jade and v3 amber once each")
    same, conflict = (2, 2, "opal"), (3, 2, "ruby")
    check("review", 0, (v3, same, conflict),
          (*finished, same + ("DONE",), conflict + ("REVIEW",)),
          (v2, v3, same, (3, 2, "other")))
    print("PASS restart: no duplicate; matching opal done, ruby vs other retained for review")


def exercise(cfg, data, scratch, deps, mode):
    recovery = mode == "--recover-audit"
    pool = mode == "--pool"
    after_commit = mode == "--after-commit"
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db,"SELECT VERSION()") == (("8.0.46",),)
        sql(db,"CREATE DATABASE box_tx_lab")
        sql(db,"""CREATE TABLE box_tx_lab.box_config (
                    id INT PRIMARY KEY, revision INT NOT NULL) ENGINE=InnoDB""")
        sql(db,"""CREATE TABLE box_tx_lab.gift_link (
                    gift VARCHAR(40) PRIMARY KEY, box_id INT NOT NULL) ENGINE=InnoDB""")
        if pool:
            sql(db, "INSERT INTO box_tx_lab.box_config VALUES (11,1),(12,1),(21,1),(22,1),(31,1),(32,1)")
        elif recovery:
            sql(db, "USE box_tx_lab")
            sql(db, "INSERT INTO box_config VALUES (1,1),(2,1),(3,1)")
            sql(db, "INSERT INTO gift_link VALUES ('old-1',1),('old-2',2),('old-3',3)")
            for statement in (HERE / "audit-recovery.sql").read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    sql(db, statement)
        elif after_commit:
            sql(db, "INSERT INTO box_tx_lab.box_config VALUES (1,1),(2,1),(3,1)")
            sql(db, """CREATE TABLE box_tx_lab.publication_audit (
                        box_id INT NOT NULL, revision INT NOT NULL,
                        PRIMARY KEY (box_id,revision)) ENGINE=InnoDB""")
        else:
            sql(db,"INSERT INTO box_tx_lab.box_config VALUES (1,1)")
    trust = scratch/"fixture-ca.p12"
    password = "fixture-public-ca"
    subprocess.run(["keytool","-importcert","-noprompt","-alias","local-ca","-file",str(data/"ca.pem"),
                    "-keystore",str(trust),"-storetype","PKCS12","-storepass",password],
                   check=True,timeout=15,capture_output=True)
    env=dict(os.environ,LAB_JDBC_PORT=str(cfg["port"]),LAB_JDBC_PASSWORD=cfg["password"],
             LAB_JDBC_TRUST=trust.as_uri(),LAB_JDBC_TRUST_PASSWORD=password)
    class_dir=scratch/"classes"
    class_dir.mkdir()
    javac=shutil.which("javac")
    compiler=[javac] if javac else ["java","-m","jdk.compiler/com.sun.tools.javac.Main"]
    jars=os.pathsep.join(str(jar) for jar in sorted(deps.glob("*.jar")))
    entry = {"--pool": "PoolVerify", "--after-commit": "AfterCommitVerify",
             "--recover-audit": "AuditRecovery"}.get(mode, "Verify")
    sources = ["AfterCommitVerify", entry] if recovery else [entry]
    subprocess.run([*compiler, "-encoding", "UTF-8", "-cp", jars, "-d", str(class_dir),
                    *(str(HERE / f"{name}.java") for name in sources)], check=True, timeout=25)
    java = ["java", "-cp", f"{class_dir}:{deps}/*"]
    if recovery:
        recover(cfg, java, env)
        return
    subprocess.run([*java, entry], check=True, timeout=35, env=env)
    with closing(pymysql.connect(**cfg)) as db:
        if pool:
            assert sql(db,"SELECT id,revision FROM box_tx_lab.box_config ORDER BY id") == tuple(
                (i,1) for i in (11,12,21,22,31,32))
            assert sql(db,"SELECT box_id FROM box_tx_lab.gift_link ORDER BY box_id") == ((31,), (32,))
            print("Independent MySQL read: 6 boxes still v1; only the two separate audit links remain")
            return
        if after_commit:
            assert sql(db, "SELECT id,revision FROM box_tx_lab.box_config ORDER BY id") == ((1,2),(2,2),(3,1))
            assert sql(db, "SELECT box_id,revision FROM box_tx_lab.publication_audit") == ((2,2),)
            print("Independent MySQL read after JVM exit: two boxes published, only box 2 has its audit")
            return
        assert sql(db,"SELECT revision FROM box_tx_lab.box_config") == ((1,),)
        assert sql(db,"SELECT gift FROM box_tx_lab.gift_link ORDER BY BINARY gift") == (
            ("JDK-new",),("class-new",))
        print("Independent final MySQL check: published revision remains 1; only two deliberately separate links remain")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,interrupt)
    server,base,lib,scratch,deps=(Path(p).resolve() for p in sys.argv[1:6])
    main(server,base,lib,exercise=lambda cfg,data: exercise(cfg,data,scratch,deps,sys.argv[6]))
