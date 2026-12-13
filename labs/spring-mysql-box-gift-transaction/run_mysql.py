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


def exercise(cfg, data, scratch, deps, mode):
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
    entry = "PoolVerify" if pool else "AfterCommitVerify" if after_commit else "Verify"
    subprocess.run([*compiler,"-encoding","UTF-8","-cp",jars,"-d",str(class_dir),str(HERE/f"{entry}.java")],
                   check=True,timeout=25)
    subprocess.run(["java","-cp",f"{class_dir}:{deps}/*",entry],check=True,timeout=35,env=env)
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
