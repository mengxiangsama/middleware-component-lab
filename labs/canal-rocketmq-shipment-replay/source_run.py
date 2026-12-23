"""True MySQL binlog -> Canal daemon -> RocketMQ -> Java/SQLite; local only."""
import hashlib
import json
import re
import sqlite3
import secrets
import shutil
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

def sql_setup(cfg, secret, routing=False, coupon_password=None, images=False):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as cur:
        cur.execute("SELECT VERSION(),@@log_bin,@@binlog_format,@@binlog_row_image")
        actual=cur.fetchone()
        if actual != ("8.0.46",1,"ROW","FULL"):
            raise RuntimeError(f"wrong source settings: {actual!r}")
        cur.execute("CREATE DATABASE lab")
        tables = ("shipment_outbox", "shipment_probe", "stock_change", "route_audit", "internal_only") \
            if routing else ("shipment_outbox",)
        if coupon_password is not None:
            tables = ("signup_member",)
            cur.execute("CREATE TABLE lab.signup_member(member_id BIGINT PRIMARY KEY) ENGINE=InnoDB")
            cur.execute("""CREATE TABLE lab.signup_coupon (
                campaign_id BIGINT NOT NULL, member_id BIGINT NOT NULL,
                PRIMARY KEY(campaign_id,member_id)
            ) ENGINE=InnoDB""")
            cur.execute("CREATE USER 'coupon_lab'@'localhost' IDENTIFIED BY %s",(coupon_password,))
            cur.execute("GRANT SELECT, INSERT ON lab.signup_coupon TO 'coupon_lab'@'localhost'")
        if images:
            tables = ("shipment_image",)
            cur.execute("""CREATE TABLE lab.shipment_image (
                id BIGINT PRIMARY KEY, status_code INT NOT NULL,
                tracking_no BIGINT NULL, rev INT NOT NULL
            ) ENGINE=InnoDB""")
            cur.execute("INSERT INTO lab.shipment_image VALUES (1,10,881234,1),(2,10,881234,11)")
        for table in (() if coupon_password is not None or images else tables):
            cur.execute(f"CREATE TABLE lab.{table}(event_id VARCHAR(40) NOT NULL PRIMARY KEY,"
                        "units INT NOT NULL) ENGINE=InnoDB")
        cur.execute("CREATE USER 'canal_lab'@'localhost' IDENTIFIED WITH mysql_native_password BY %s",(secret,))
        cur.execute("GRANT REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO 'canal_lab'@'localhost'")
        for table in tables:
            cur.execute(f"GRANT SELECT ON lab.{table} TO 'canal_lab'@'localhost'")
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

def routing_fixture(cfg):
    rows = {
        "shipment_outbox": (("S-100", 3),),
        "shipment_probe": (("END-lab_cdc_shipping", 0),),
        "stock_change": (("I-100", 4), ("END-lab_cdc_stock", 0)),
        "route_audit": (("A-100", 5), ("END-lab_cdc_default", 0)),
        "internal_only": (("X-100", 99),),
    }
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        conn.begin()
        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('ROLLBACK-100',90)")
        conn.rollback()
        for table, data in rows.items():
            business = [row for row in data if not row[0].startswith("END-")]
            if business:
                cur.executemany(f"INSERT INTO lab.{table} VALUES (%s,%s)", business)
        # Commit the three marker rows separately, and after all business rows.
        for table, data in rows.items():
            for row in data:
                if row[0].startswith("END-"):
                    cur.execute(f"INSERT INTO lab.{table} VALUES (%s,%s)", row)
        for table, data in rows.items():
            cur.execute(f"SELECT event_id, units FROM lab.{table} ORDER BY event_id")
            if cur.fetchall() != tuple(sorted(data)):
                raise RuntimeError(f"wrong source rows in {table}")
        print("Routing MySQL: committed S-100=3 I-100=4 A-100=5 X-100=99; ROLLBACK-100 absent")


def image_fixture(cfg):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        for mode, i, base in (("MINIMAL", 1, 0), ("FULL", 2, 10)):
            cur.execute("SET SESSION binlog_row_image=%s", (mode,))
            cur.execute("UPDATE lab.shipment_image SET status_code=20, rev=%s WHERE id=%s", (base+2,i))
            cur.execute("UPDATE lab.shipment_image SET tracking_no=NULL, rev=%s WHERE id=%s", (base+3,i))
            cur.execute("UPDATE lab.shipment_image SET status_code=30, rev=%s WHERE id=%s", (base+4,i))
            conn.begin()
            cur.execute("UPDATE lab.shipment_image SET status_code=90, rev=%s WHERE id=%s", (base+5,i))
            conn.rollback()
        cur.execute("INSERT INTO lab.shipment_image VALUES (99,0,NULL,99)")
        cur.execute("SELECT id,status_code,tracking_no,rev FROM lab.shipment_image ORDER BY id")
        actual = cur.fetchall()
        if actual != ((1,30,None,4),(2,30,None,14),(99,0,None,99)):
            raise AssertionError(f"unexpected source: {actual!r}")
        print(f"Image MySQL final: {actual!r}")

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

def file_cursor(path):
    # This intentionally reads the verified Canal release's default file-instance JSON.
    try:
        document=json.loads(path.read_text())
        if document["destination"] != "example":
            raise RuntimeError("unexpected Canal destination")
        cursors=[d["cursor"]["postion"] for d in document["clientDatas"] if d.get("cursor")]
        if len(cursors)==1:
            return cursors[0]["journalName"], int(cursors[0]["position"])
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return None

def inspect_backup(candidate, expected_sha256, expected_uuid, expected_cursor, cur):
    # Read once and return the checked bytes; never reopen an unverified candidate to stage it.
    # The expected values must come from the preserved record, not from this candidate.
    try:
        backup = candidate.read_bytes()
    except OSError as exc:
        raise ValueError("backup unreadable") from exc
    if hashlib.sha256(backup).hexdigest() != expected_sha256:
        raise ValueError("backup digest mismatch")
    try:
        document = json.loads(backup)
        if document["destination"] != "example":
            raise ValueError("wrong destination")
        positions = [data["cursor"]["postion"] for data in document["clientDatas"] if data.get("cursor")]
        pos, = positions
        journal, offset = pos["journalName"], pos["position"]
        if not isinstance(journal, str) or type(offset) is not int or offset < 4:
            raise ValueError("invalid coordinate")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("invalid backup cursor") from exc
    if (journal, offset) != expected_cursor:
        raise ValueError("coordinate differs from reviewed recovery point")
    cur.execute("SELECT @@GLOBAL.server_uuid")
    if cur.fetchone()[0] != expected_uuid:
        raise ValueError("source UUID mismatch")
    cur.execute("SHOW BINARY LOGS")
    sizes = {row[0]: row[1] for row in cur.fetchall()}
    if journal not in sizes or offset > sizes[journal]:
        raise ValueError("source log absent or shorter than backup offset")
    return backup


INITIAL=(("AFTER-MARK",5),("COMMITTED-A",3),("COMMITTED-B",4))
FINAL=tuple(sorted(INITIAL+(("RESTART-OFFLINE",6),("RESTART-ONLINE",8))))

def sink_state(path):
    with closing(sqlite3.connect(path,timeout=1)) as db:
        return tuple(db.execute("SELECT event_id,units FROM inbox ORDER BY event_id")), db.execute(
            "SELECT total FROM shipped WHERE id=1").fetchone()[0]

def source(cfg, canal, work, common, cp, env, names, bp, mode):
    coupons=mode=="--source-signup-coupons"
    images=mode in {"--source-row-image-flat", "--source-row-image-binary"}
    unflushed=mode=="--source-unflushed"
    routing=mode in {"--source-routing", "--source-routing-broad"}
    guarded_meta=mode=="--source-guarded-meta"
    restore_meta=guarded_meta or mode=="--source-restore-meta"
    empty_meta=restore_meta or mode=="--source-empty-meta"
    no_bootstrap=empty_meta or mode=="--source-retained-meta"
    restart=no_bootstrap or mode in {"--source-restart", "--source-unflushed"}
    route_rules = ["lab_cdc_shipping:lab.shipment_outbox", "lab_cdc_stock:lab.stock_change",
                   "lab_cdc_shipping:lab.shipment_probe"]
    if mode == "--source-routing-broad":
        # Two backslashes in the file become one in Java Properties.
        route_rules.insert(0, r"lab_cdc_stock:lab\\.shipment_out.*")
    # Canal sends the replication login in COM_REGISTER_SLAVE;
    # the MySQL 8.0.46 fixture rejects reporting longer strings.
    secret=secrets.token_hex(12)
    client_env=dict(env)
    coupon_password=secrets.token_hex(21) if coupons else None
    if coupons:
        trust=work/"coupon-ca.p12"
        trust_password="local-fixture-ca"
        subprocess.run(["keytool","-importcert","-noprompt","-alias","coupon-ca",
                        "-file",cfg["ssl_ca"],"-keystore",str(trust),"-storetype","PKCS12",
                        "-storepass",trust_password], check=True, timeout=12, capture_output=True)
        client_env.update(LAB_COUPON_PASSWORD=coupon_password, LAB_MYSQL_PORT=str(cfg["port"]),
                          LAB_COUPON_TRUST=trust.as_uri(), LAB_COUPON_TRUST_PASSWORD=trust_password)
    file, position=sql_setup(cfg,secret,routing,coupon_password,images)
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
        "canal.file.flush.period":30000 if unflushed else 1000,
        "canal.auto.scan":"false",
        "canal.destinations":"example",
        "canal.instance.parser.parallel":"false",
        "canal.instance.memory.buffer.size":"512",
        "canal.mq.flatMessage":"true" if (routing or coupons or mode=="--source-row-image-flat") else "false",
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
        "canal.instance.gtidon":"false",
        "canal.instance.dbUsername":"canal_lab",
        "canal.instance.dbPassword":secret,
        "canal.instance.tsdb.enable":"false",
        "canal.instance.filter.regex":"lab[.](shipment_outbox|shipment_probe|stock_change|route_audit)"
            if routing else ("lab[.]signup_member" if coupons else
                ("lab[.]shipment_image" if images else "lab[.]shipment_outbox")),
        "canal.mq.topic":"lab_cdc_default" if routing else ("lab_signup_coupon" if coupons else
            ("lab_cdc_shipment_images" if images else "lab_canal_shipment_replay")),
        "canal.mq.dynamicTopic":",".join(route_rules) if routing else "",
        "canal.mq.partition":0,
    })
    (work/"canal-pos").mkdir()
    ready_file=work/"reader.ready"
    with ExitStack() as procs:
        try:
            out=procs.enter_context((work/"source-reader.log").open("w+"))
            sink=work/"source-sink.sqlite"
            capture_args = [str(HERE/"FlatRoutes.java"),names,str(bp),str(ready_file),mode] if routing else [
                str(HERE/"Replay.java"),names,str(bp),str(sink),str(ready_file),"--source-restore-meta" if guarded_meta else mode]
            if coupons:
                capture_args=[str(HERE/"SignupCoupons.java"),names,str(bp),str(ready_file)]
            elif images:
                capture_args=[str(HERE/"ShipmentImages.java"),names,str(bp),str(ready_file),mode]
            reader=subprocess.Popen(common+["-cp",cp+(":"+env["LAB_COUPON_JAR"] if coupons else "")]+capture_args,
                                    cwd=work, env=client_env, stdout=out, stderr=out)
            procs.callback(stop,reader)
            await_running(ready_file.exists,[reader],25,"RocketMQ capture reader not ready")
            console=procs.enter_context((work/"canal.log").open("w+"))
            daemon_env=dict(env, HOME=str(work), canal_logpath=str(work/"canal-logs"))

            def launch():
                daemon=subprocess.Popen([
                    "java","-Xmx384m","-XX:ActiveProcessorCount=2","-Duser.home="+str(work),
                    "-Djava.net.preferIPv4Stack=true","-DappName=otter-canal",
                    "-Dlogback.configurationFile="+str(conf/"logback.xml"),
                    "-Dcanal.conf="+str(conf/"canal.properties"),
                    "-cp",f"{conf}:{canal}/lib/*","com.alibaba.otter.canal.deployer.CanalLauncher"],
                    cwd=work, env=daemon_env, stdout=console, stderr=console)
                procs.callback(stop,daemon)
                return daemon

            def dump_ids(cur):
                cur.execute("SELECT ID FROM information_schema.PROCESSLIST WHERE USER='canal_lab' AND COMMAND LIKE 'Binlog Dump%'")
                return {entry[0] for entry in cur.fetchall()}

            daemon=launch()
            with closing(pymysql.connect(**cfg)) as mysql, mysql.cursor() as cur:
                await_running(lambda: len(dump_ids(cur))==1,[daemon,reader],32,"Canal did not open a binlog dump")
                if guarded_meta:
                    cur.execute("SELECT @@GLOBAL.server_uuid")
                    source_uuid = cur.fetchone()[0]
                if coupons:
                    mysql.begin()
                    cur.execute("INSERT INTO lab.signup_member VALUES (999)")
                    mysql.rollback()
                    cur.execute("INSERT INTO lab.signup_member VALUES (9007199254740992),(9007199254740993)")
                elif images:
                    image_fixture(cfg)
                else:
                    (routing_fixture if routing else fixture)(cfg)
                if restart:
                    meta=work/"canal-pos/example/meta.dat"
                    await_running(lambda: sink_state(sink)==(INITIAL,12),[daemon,reader],15,
                                  "first phase not durable")
                    cur.execute("SHOW MASTER STATUS")
                    before_stop=cur.fetchone()[:2]
                    if before_stop[0]!=file or before_stop[1]<=position:
                        raise RuntimeError(f"unexpected pre-stop binlog boundary {before_stop}")
                    cur.execute("SHOW BINLOG EVENTS IN %s FROM %s",(file,position))
                    commits=[(row[1],row[4]) for row in cur.fetchall() if row[2]=="Xid"]
                    if len(commits)!=2 or commits[-1][1]!=before_stop[1]:
                        raise RuntimeError(f"expected two fixture commits before stop: {commits}")
                    last_commit_start=commits[-1][0]

                    def flushed():
                        cursor=file_cursor(meta)
                        return (cursor is not None and cursor[0]==file
                                and last_commit_start<=cursor[1]<=before_stop[1])
                    await_running(flushed,[daemon,reader],42 if unflushed else 12,"no advanced cursor in meta.dat")
                    saved=file_cursor(meta)
                    if saved is None:
                        raise RuntimeError("file cursor unavailable")
                    pre_kill_rows,pre_kill_total=INITIAL,12
                    extra=()
                    if unflushed:
                        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('RESTART-UNFLUSHED',7)")
                        cur.execute("SHOW MASTER STATUS")
                        sent_watermark=cur.fetchone()[:2]
                        extra=(("RESTART-UNFLUSHED",7),)
                        pre_kill_rows,pre_kill_total=tuple(sorted(INITIAL+extra)),19
                        if sent_watermark[0]!=file or sent_watermark[1]<=before_stop[1]:
                            raise RuntimeError("the 7-unit commit must advance the same MySQL file")
                        await_running(lambda: sink_state(sink)==(pre_kill_rows,pre_kill_total),
                                      [daemon,reader],12,"the new event must be durable downstream before killing Canal")
                        if file_cursor(meta)!=saved:
                            raise RuntimeError("did not observe a stale file cursor after downstream commit")
                        print(f"Source unflushed: MySQL tip {sent_watermark}, persisted cursor still {saved}, "
                              f"committed sink {len(pre_kill_rows)}/{pre_kill_total}")
                        before_stop=sent_watermark
                    previous_dump=dump_ids(cur)
                    if len(previous_dump)!=1:
                        raise RuntimeError("no unique pre-stop Binlog Dump")
                    daemon.kill()
                    if daemon.wait(6)!=-signal.SIGKILL:
                        raise RuntimeError("fixture Canal daemon did not stop by SIGKILL")
                    if file_cursor(meta) != saved:
                        raise RuntimeError("expected persisted cursor to survive process exit")
                    if guarded_meta:
                        # Record the reviewed point before writes resume during the outage.
                        manifest_sha256 = hashlib.sha256(meta.read_bytes()).hexdigest()
                    cur.execute("INSERT INTO lab.shipment_outbox VALUES ('RESTART-OFFLINE',6)")
                    cur.execute("SHOW MASTER STATUS")
                    offline=cur.fetchone()[:2]
                    if offline[0]!=file or offline[1]<=before_stop[1] or sink_state(sink)!=(pre_kill_rows,pre_kill_total):
                        raise RuntimeError("offline-commit fixture failed")
                    print(f"Source restart: bootstrap {file}:{position}, persisted {saved}, before stop {before_stop}; "
                          f"offline commit {offline}, sink stays {len(pre_kill_rows)}/{pre_kill_total} while Canal is absent")
                    # Compare two otherwise identical restarts without a configured bootstrap.
                    # Never delete or edit the saved files; the empty branch uses a new path.
                    if no_bootstrap:
                        rewrite(conf/"example/instance.properties", {
                            "canal.instance.master.journal.name":"",
                            "canal.instance.master.position":"",
                            "canal.instance.master.timestamp":"",
                            "canal.instance.master.gtid":"",
                        })
                    if empty_meta:
                        empty=work/"canal-pos-empty"
                        empty.mkdir()
                        rewrite(conf/"canal.properties", {"canal.file.data.dir":empty})
                    # The release logback.xml writes destination logs relative to the JVM CWD.
                    if no_bootstrap:
                        parser_log=work.parent/"logs/example/example.log"
                        log_offset=parser_log.stat().st_size
                    # The Java reader and Broker stay alive; only Canal is relaunched.
                    daemon=launch()
                    # An idle MySQL dump thread can outlive the killed socket until
                    # the server tries to send again. Identify a new connection.
                    await_running(lambda: bool(dump_ids(cur)-previous_dump),[daemon,reader],25,
                                  "no new Canal Binlog Dump connection")
                    if no_bootstrap:
                        marker="prepare to find start position just show master status"
                        with parser_log.open("rb") as parser:
                            parser.seek(log_offset)
                            restart_log=parser.read().decode(errors="replace")
                        saw_latest=marker in restart_log
                        match=re.search(r"find start position successfully, EntryPosition\[[^\n]*?"
                                        r"journalName=([^,]+),position=(\d+),",restart_log)
                        if match is None:
                            raise RuntimeError("Canal restart log did not report a selected coordinate")
                        selected=match[1],int(match[2])
                        expected_position=offline if empty_meta else saved
                        saw_saved="prepare to find start position just last position" in restart_log
                        if saw_latest!=empty_meta or saw_saved==empty_meta or selected!=expected_position:
                            raise RuntimeError(f"unexpected restart branch or position: {saw_latest}, "
                                               f"{selected}; expected {expected_position}")
                        if empty_meta and file_cursor(meta)!=saved:
                            raise RuntimeError("empty-path trial changed the original persisted cursor")
                        print(f"Source restart branch: empty_meta={empty_meta}, "
                              f"SHOW MASTER STATUS fallback={saw_latest}, selected {selected}")
                    cur.execute("INSERT INTO lab.shipment_outbox VALUES ('RESTART-ONLINE',8)")
                    cur.execute("SELECT event_id,units FROM lab.shipment_outbox ORDER BY event_id")
                    source_rows=cur.fetchall()
                    if source_rows!=tuple(sorted(FINAL+extra)):
                        raise RuntimeError("final MySQL fixture differs")
                    if restore_meta:
                        # Prove a business gap, not just an absence on the broker at an arbitrary instant.
                        partial=tuple(sorted(INITIAL+(("RESTART-ONLINE",8),)))
                        await_running(lambda: sink_state(sink)==(partial,20),[daemon,reader],15,
                                      "empty-directory restart did not reach the online marker")
                        print("Source gap confirmed: MySQL 5/26, target 4/20 after online marker")
                        empty_dump=dump_ids(cur)
                        daemon.kill()
                        if daemon.wait(6)!=-signal.SIGKILL:
                            raise RuntimeError("empty-directory test daemon did not exit")
                        cur.execute("SHOW BINARY LOGS")
                        if saved[0] not in {row[0] for row in cur.fetchall()} or file_cursor(meta)!=saved:
                            raise RuntimeError("cannot restore: missing binlog or preserved cursor changed")
                        restored=work/"canal-pos-restored"
                        (restored/"example").mkdir(parents=True)
                        if guarded_meta:
                            original = meta.read_bytes()
                            absent = work/"absent.meta.dat"
                            uuid = source_uuid
                            prior_dumps = dump_ids(cur)
                            broken = work/"truncated.meta.dat"
                            broken.write_bytes(original[:len(original)//2])
                            bad_json_digest = hashlib.sha256(broken.read_bytes()).hexdigest()
                            for candidate, digest, identity, reason in (
                                (absent, manifest_sha256, uuid, "backup unreadable"),
                                (broken, manifest_sha256, uuid, "backup digest mismatch"),
                                (broken, bad_json_digest, uuid, "invalid backup cursor"),
                                (meta, manifest_sha256, uuid+"-different", "source UUID mismatch"),
                            ):
                                try:
                                    inspect_backup(candidate, digest, identity, saved, cur)
                                except ValueError as exc:
                                    if str(exc) != reason:
                                        raise
                                else:
                                    raise RuntimeError(f"gate accepted bad backup: {reason}")
                                if (dump_ids(cur)-prior_dumps or (restored/"example/meta.dat").exists()
                                        or sink_state(sink)!=(partial,20)):
                                    raise RuntimeError("a rejected backup advanced the fixture")
                                print(f"Source preflight rejected: {reason}; no new binlog reader, target 4/20")
                            checked = inspect_backup(meta, manifest_sha256, uuid, saved, cur)
                            (restored/"example/meta.dat").write_bytes(checked)
                            if meta.read_bytes() != original:
                                raise RuntimeError("preflight changed the preserved backup")
                        else:
                            shutil.copyfile(meta,restored/"example/meta.dat")
                        rewrite(conf/"canal.properties", {"canal.file.data.dir":restored})
                        log_offset=parser_log.stat().st_size
                        daemon=launch()
                        await_running(lambda: bool(dump_ids(cur)-empty_dump),[daemon,reader],25,
                                      "restored directory did not open a new Binlog Dump")
                        with parser_log.open("rb") as parser:
                            parser.seek(log_offset)
                            restore_log=parser.read().decode(errors="replace")
                        match=re.search(r"find start position successfully, EntryPosition\[[^\n]*?"
                                        r"journalName=([^,]+),position=(\d+),",restore_log)
                        if (match is None or (match[1],int(match[2]))!=saved
                                or "prepare to find start position just last position" not in restore_log):
                            raise RuntimeError("did not resume from the unchanged saved cursor")
                        cur.execute("INSERT INTO lab.shipment_outbox VALUES ('RESTORE-MARK',9)")
                        cur.execute("SELECT event_id,units FROM lab.shipment_outbox ORDER BY event_id")
                        source_rows=cur.fetchall()
                        if source_rows!=tuple(sorted(FINAL+(("RESTORE-MARK",9),))):
                            raise RuntimeError("unexpected restored source rows")
                        print(f"Source restored: old cursor {saved}, final source 6/35")
                    if no_bootstrap:
                        print(f"Source MySQL final: {source_rows}; {sum(units for _,units in source_rows)} units")
            if reader.wait(55 if coupons else 45)!=0: raise RuntimeError("source capture failed")
            if coupons:
                with closing(pymysql.connect(**cfg)) as mysql, mysql.cursor() as cur:
                    cur.execute("SELECT member_id FROM lab.signup_member ORDER BY member_id")
                    assert cur.fetchall()==((9007199254740992,),(9007199254740993,))
                    cur.execute("SELECT campaign_id,member_id FROM lab.signup_coupon ORDER BY member_id")
                    assert cur.fetchall()==((7,9007199254740992),(7,9007199254740993))
                    print("Coupon MySQL final: exactly two matching durable grants, rolled-back member absent")
            if restore_meta and (sink_state(sink)!=(source_rows,35) or file_cursor(meta)!=saved):
                raise RuntimeError("restored target differs from source or original cursor was overwritten")
            out.seek(0)
            for line in out:
                if line.startswith(("Source ", "SQLite ", "Routing ", "Coupon ", "Image ")):
                    print(line.rstrip())
        except BaseException:
            candidates=[work/"canal.log",work/"source-reader.log"]
            candidates.extend(sorted((work.parent/"logs").glob("**/example.log"))[:2])
            for f in candidates:
                if f.exists():
                    print(f.name,read_tail(f,secret).replace(coupon_password or secret,"<redacted>"),file=sys.stderr)
            raise

if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    check_network()
    server,base,lib,mq,deps,canal,work=[Path(p).resolve() for p in sys.argv[1:8]]
    mode=sys.argv[8] if len(sys.argv)>8 else "--source"
    main(server,base,lib,exercise=lambda cfg,_data: run(mq,deps,work,
         exercise=lambda root,java,cp,env,names,bp:
            source(cfg,canal,root,java,f"{cp}:{deps}/*",env,names,bp,mode)))
