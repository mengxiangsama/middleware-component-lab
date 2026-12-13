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


def exercise(cfg, data, scratch, deps):
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db,"SELECT VERSION()") == (("8.0.46",),)
        sql(db,"CREATE DATABASE box_tx_lab")
        sql(db,"""CREATE TABLE box_tx_lab.box_config (
                    id INT PRIMARY KEY, revision INT NOT NULL) ENGINE=InnoDB""")
        sql(db,"""CREATE TABLE box_tx_lab.gift_link (
                    gift VARCHAR(40) PRIMARY KEY, box_id INT NOT NULL) ENGINE=InnoDB""")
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
    subprocess.run([*compiler,"-encoding","UTF-8","-cp",jars,"-d",str(class_dir),str(HERE/"Verify.java")],
                   check=True,timeout=25)
    subprocess.run(["java","-cp",f"{class_dir}:{deps}/*","Verify"],check=True,timeout=35,env=env)
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db,"SELECT revision FROM box_tx_lab.box_config") == ((1,),)
        assert sql(db,"SELECT gift FROM box_tx_lab.gift_link ORDER BY BINARY gift") == (
            ("JDK-new",),("class-new",))
        print("Independent final MySQL check: published revision remains 1; only two deliberately separate links remain")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,interrupt)
    server,base,lib,scratch,deps=(Path(p).resolve() for p in sys.argv[1:])
    main(server,base,lib,exercise=lambda cfg,data: exercise(cfg,data,scratch,deps))
