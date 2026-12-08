"""True MySQL binlog -> Canal daemon -> RocketMQ -> Java/SQLite; local only."""
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, closing
from pathlib import Path

import pymysql
from run import HERE, check_network, run, stop
from verify import interrupt, main

def rewrite(path, settings):
    prior = path.read_text()
    kept = [line for line in prior.splitlines() if line.split("=",1)[0].strip() not in settings]
    kept += [f"{key}={value}" for key,value in settings.items()]
    path.write_text("\n".join(kept)+"\n")

def sql_setup(cfg, secret):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as cur:
        cur.execute("SELECT VERSION(),@@log_bin,@@binlog_format,@@binlog_row_image")
        actual=cur.fetchone()
        if actual != ("8.0.46",1,"ROW","FULL"):
            raise RuntimeError(f"wrong source settings: {actual!r}")
        cur.execute("CREATE DATABASE lab")
        cur.execute("CREATE TABLE lab.shipment_outbox(event_id VARCHAR(32) NOT NULL PRIMARY KEY,units INT NOT NULL) ENGINE=InnoDB")
        cur.execute("CREATE USER 'canal_lab'@'localhost' IDENTIFIED WITH mysql_native_password BY %s",(secret,))
        cur.execute("GRANT REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO 'canal_lab'@'localhost'")
        cur.execute("GRANT SELECT ON lab.shipment_outbox TO 'canal_lab'@'localhost'")
        cur.execute("SHOW MASTER STATUS")
        return cur.fetchone()[:2]

def fixture(cfg):
    with closing(pymysql.connect(**cfg)) as source, source.cursor() as cur:
        source.begin()
        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('ROLLED-BACK',99)")
        source.rollback()
        source.begin()
        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('COMMITTED-A',3),('COMMITTED-B',4)")
        source.commit()
        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('AFTER-MARK',5)")
        cur.execute("SELECT event_id,units FROM lab.shipment_outbox ORDER BY event_id")
        result=cur.fetchall()
        if result!=(("AFTER-MARK",5),("COMMITTED-A",3),("COMMITTED-B",4)):
            raise RuntimeError(f"unexpected source state: {result!r}")
        print(f"MySQL committed source rows: {result!r}; 99 rolled back")

def await_running(test, processes, seconds, why):
    deadline = time.monotonic()+seconds
    while time.monotonic()<deadline:
        if any(p.poll() is not None for p in processes):
            break
        if test():
            return
        time.sleep(.2)
    raise RuntimeError(f"{why}; process status {[p.poll() for p in processes]}")

def read_tail(path, secret):
    with path.open("rb") as f:
        f.seek(max(0,path.stat().st_size-13000))
        return f.read().decode(errors="replace").replace(secret,"<redacted>")

def source(cfg, canal, work, common, cp, env, names, bp):
    # Canal sends the replication login in COM_REGISTER_SLAVE;
    # the MySQL 8.0.46 fixture rejects reporting longer strings.
    secret=secrets.token_hex(12)
    file, position=sql_setup(cfg,secret)
    conf=canal/"conf"
    # Isolate optional management/metrics listeners as well as the broker.
    with ExitStack() as sockets:
        reserve=[sockets.enter_context(socket.socket()) for _ in range(3)]
        for s in reserve: s.bind(("127.0.0.1",0))
        canal_port,admin_port,metrics_port=[s.getsockname()[1] for s in reserve]
    rewrite(conf/"canal.properties", {
        "canal.ip":"127.0.0.1",
        "canal.port":canal_port,
        "canal.admin.port":admin_port,
        "canal.metrics.pull.port":metrics_port,
        "canal.serverMode":"rocketMQ",
        "canal.withoutNetty":"true",
        "canal.conf.dir":conf,
        "canal.file.data.dir":work/"canal-pos",
        "canal.auto.scan":"false",
        "canal.destinations":"example",
        "canal.instance.parser.parallel":"false",
        "canal.instance.memory.buffer.size":"512",
        "canal.mq.flatMessage":"false",
        "canal.mq.send.thread.size":2,
        "canal.mq.build.thread.size":2,
        "rocketmq.namesrv.addr":names,
        "rocketmq.producer.group":"lab-true-canal-source",
    })
    rewrite(conf/"example/instance.properties", {
        "canal.instance.mysql.slaveId":47,
        "canal.instance.master.address":f"127.0.0.1:{cfg['port']}",
        "canal.instance.master.journal.name":file,
        "canal.instance.master.position":position,
        "canal.instance.dbUsername":"canal_lab",
        "canal.instance.dbPassword":secret,
        "canal.instance.tsdb.enable":"false",
        "canal.instance.filter.regex":"lab[.]shipment_outbox",
        "canal.mq.topic":"lab_canal_shipment_replay",
        "canal.mq.partition":0,
    })
    (work/"canal-pos").mkdir()
    ready_file=work/"reader.ready"
    with ExitStack() as procs:
        try:
            out=procs.enter_context((work/"source-reader.log").open("w+"))
            reader=subprocess.Popen(common+["-cp",cp,str(HERE/"Replay.java"),names,str(bp),
                                            str(work/"source-sink.sqlite"),str(ready_file)],
                                    cwd=work, env=env, stdout=out, stderr=out)
            procs.callback(stop,reader)
            await_running(ready_file.exists,[reader],25,"RocketMQ capture reader not ready")
            console=procs.enter_context((work/"canal.log").open("w+"))
            daemon_env=dict(env, HOME=str(work), canal_logpath=str(work/"canal-logs"))
            daemon=subprocess.Popen([
                "java","-Xmx384m","-XX:ActiveProcessorCount=2","-Duser.home="+str(work),
                "-Djava.net.preferIPv4Stack=true","-DappName=otter-canal",
                "-Dlogback.configurationFile="+str(conf/"logback.xml"),
                "-Dcanal.conf="+str(conf/"canal.properties"),
                "-cp",f"{conf}:{canal}/lib/*","com.alibaba.otter.canal.deployer.CanalLauncher"],
                cwd=work, env=daemon_env, stdout=console, stderr=console)
            procs.callback(stop,daemon)
            with closing(pymysql.connect(**cfg)) as mysql, mysql.cursor() as cur:
                def dumping():
                    cur.execute("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE USER='canal_lab' AND COMMAND LIKE 'Binlog Dump%'")
                    return cur.fetchone()[0] == 1
                await_running(dumping,[daemon,reader],32,"Canal did not open a binlog dump")
            fixture(cfg)
            if reader.wait(45)!=0: raise RuntimeError("source capture failed")
            out.seek(0)
            for line in out:
                if line.startswith(("Source ", "SQLite ")):
                    print(line.rstrip())
        except BaseException:
            candidates=[work/"canal.log",work/"source-reader.log"]
            candidates.extend(sorted((work.parent/"logs").glob("**/example.log"))[:2])
            for f in candidates:
                if f.exists():
                    print(f.name,read_tail(f,secret),file=sys.stderr)
            raise

if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    check_network()
    server,base,lib,mq,deps,canal,work=[Path(p).resolve() for p in sys.argv[1:]]
    main(server,base,lib,exercise=lambda cfg,_data: run(mq,deps,work,
         exercise=lambda root,java,cp,env,names,bp:
            source(cfg,canal,root,java,f"{cp}:{deps}/*",env,names,bp)))
