"""RocketMQ 5.3.4 remoting client -> local checkout endpoint -> MySQL."""
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

import pymysql
from run_lab import HERE as MYSQL_LAB, SCAN, attempt_close, attempt_payment, commit_attempt, read, state
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
PENDING = ("PENDING", ((0,7), (0,11)))
PAID = ("PAID", ((0,7), (0,11)))
CLOSED = ("CLOSED", ((1,10), (1,15)))


def epoch_ms():
    return time.time_ns()//1_000_000


def check_network():
    # A single-node RocketMQ Broker still creates an HA listener. Refuse to
    # launch it unless the network namespace contains loopback and nothing else.
    devices = {line.split(":",1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]}
    if devices != {"lo"}:
        raise SystemExit("RocketMQ lab requires an isolated Linux network namespace with only loopback")


def choose_ports():
    for _ in range(20):
        with ExitStack() as stack:
            names = []
            for _ in range(3):
                sock = stack.enter_context(socket.socket())
                sock.bind(("127.0.0.1",0))
                names.append(sock.getsockname()[1])
            if names[1]-2 not in names:
                fast = stack.enter_context(socket.socket())
                try:
                    fast.bind(("127.0.0.1",names[1]-2))
                except OSError:
                    continue
                return names
    raise RuntimeError("no available pair of RocketMQ ports")

def boot_ready(proc, port):
    until = time.monotonic()+14
    while proc.poll() is None and time.monotonic()<until:
        try:
            with socket.create_connection(("127.0.0.1",port),timeout=.25):
                return
        except OSError:
            time.sleep(.08)
    raise RuntimeError(f"isolated broker process did not bind port {port}")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(7)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(3)


def admin_schema(config):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(),@@default_storage_engine")
        assert cur.fetchone() == ("8.0.46","InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE rocket_timeout_lab")
        db.select_db("rocket_timeout_lab")
        for ddl in (MYSQL_LAB/"schema.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
    return dict(config,database="rocket_timeout_lab")


def checkout_endpoint(config, prepared, outcomes, lock):
    class CheckoutEndpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                count=int(self.headers.get("Content-Length","0"))
                assert 0<count<=24
                payload=int(self.rfile.read(count))
                if self.path=="/prepare":
                    with lock, closing(pymysql.connect(**config)) as db, db.cursor() as cur:
                        assert not prepared and payload>=epoch_ms()+1000
                        prepared.append(payload)
                        for oid in range(11,16):
                            expires=payload+60000 if oid==15 else payload
                            cur.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)",(oid,expires))
                            cur.executemany("INSERT INTO sku_stock VALUES (%s,%s)",[(oid*10+1,7),(oid*10+2,11)])
                            cur.executemany("INSERT INTO reservation(order_id,sku_id,quantity) VALUES (%s,%s,%s)",
                                            [(oid,oid*10+1,3),(oid,oid*10+2,4)])
                        assert commit_attempt(db,attempt_payment,12,payload-1)
                    self.reply(200)
                    return
                prefix, suffix=self.path.rsplit("/",1)
                oid=int(suffix)
                assert prefix=="/order" and oid in (11,12,14,15)
                now=epoch_ms()
                assert len(prepared)==1 and now>=prepared[0]
                with closing(pymysql.connect(**config)) as db:
                    if oid==14 and payload==0:
                        try:
                            commit_attempt(db,lambda *a: attempt_close(*a,fail_after_first=True),oid,now)
                        except RuntimeError as error:
                            assert str(error)=="injected failure after first SKU"
                        else:
                            raise AssertionError("injected checkout failure not hit")
                        with closing(pymysql.connect(**config)) as other:
                            assert state(other,oid)==PENDING
                        with lock:
                            outcomes[oid].append((payload,"rollback"))
                        self.reply(503)
                        return
                    closed=commit_attempt(db,attempt_close,oid,now)
                    with lock:
                        outcomes[oid].append((payload,closed))
                self.reply(200)
            except (AssertionError,ValueError,pymysql.MySQLError) as error:
                with lock:
                    outcomes["errors"].append(repr(error))
                self.reply(500)

        def reply(self, code):
            self.send_response(code)
            self.send_header("Content-Length","0")
            self.end_headers()

        def log_message(self,*_):
            pass
    return CheckoutEndpoint


def verify_stack(config, mq, root):
    config=admin_schema(config)
    ns,bp,ha=choose_ports()
    na,ba=f"127.0.0.1:{ns}",f"127.0.0.1:{bp}"
    (root/"names.properties").write_text(f"bindAddress=127.0.0.1\nlistenPort={ns}\n")
    (root/"broker.properties").write_text(f"""namesrvAddr={na}
bindAddress=127.0.0.1
listenPort={bp}
haListenPort={ha}
brokerIP1=127.0.0.1
brokerName=isolated-checkout
brokerClusterName=isolated-test
brokerId=0
brokerRole=ASYNC_MASTER
flushDiskType=ASYNC_FLUSH
storePathRootDir={root}/store
mappedFileSizeCommitLog=16777216
autoCreateTopicEnable=false
enableControllerMode=false
""")
    common=["java", "-Xms128m", "-Xmx384m", "-XX:MaxDirectMemorySize=512m", "-XX:ActiveProcessorCount=3",
            "--add-opens=java.base/java.nio=ALL-UNNAMED","--add-opens=java.base/sun.nio.ch=ALL-UNNAMED",
            f"-Duser.home={root}",f"-Drocketmq.home.dir={mq}","-Djava.net.preferIPv4Stack=true",
            "-cp",f"{mq}/conf:{mq}/lib/*"]
    prepared=[]
    outcomes={11:[],12:[],14:[],15:[],"errors":[]}
    lock=Lock()
    with ExitStack() as stack:
        logs={}
        for label,clazz,port in [
                ("names","org.apache.rocketmq.namesrv.NamesrvStartup",ns),
                ("broker","org.apache.rocketmq.broker.BrokerStartup",bp)]:
            out=stack.enter_context((root/f"{label}.log").open("w+"))
            logs[label]=out
            proc=subprocess.Popen(common+[clazz,"-c",str(root/f"{label}.properties")],stdout=out,stderr=out)
            stack.callback(stop,proc)
            boot_ready(proc,port)
        # Allow the single Broker's initial route advertisement before creating the DELAY topic.
        time.sleep(11)
        server=ThreadingHTTPServer(("127.0.0.1",0),checkout_endpoint(config,prepared,outcomes,lock))
        stack.callback(server.server_close)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        stack.callback(thread.join,3)
        stack.callback(server.shutdown)
        out=stack.enter_context((root/"client.log").open("w+"))
        logs["client"]=out
        try:
            subprocess.run(common+[str(HERE/"CheckoutWake.java"),na,ba,
                                   f"http://127.0.0.1:{server.server_port}"],
                           stdout=out,stderr=out,check=True,timeout=50)
            outcomes[11].sort(reverse=True)
            assert outcomes=={11:[(0,True),(0,False)],12:[(0,False)],
                              14:[(0,"rollback"),(1,True)],15:[(0,False)],"errors":[]},outcomes
            with closing(pymysql.connect(**config)) as db:
                assert state(db,13)==PENDING
                cutoff=epoch_ms()
                assert read(db,SCAN,(cutoff,-1,-1,0,8))==((13,prepared[0]),)
                assert commit_attempt(db,attempt_close,13,cutoff)
                assert read(db,SCAN,(cutoff,-1,-1,0,8))==()
                assert {oid:state(db,oid) for oid in range(11,16)}=={
                    11:CLOSED,12:PAID,13:CLOSED,14:CLOSED,15:PENDING}
        except BaseException:
            print("observed callbacks",outcomes,file=sys.stderr)
            for label,log in logs.items():
                log.seek(0); print(label,log.read()[-2600:],file=sys.stderr)
            raise
    print("PASS RocketMQ 5.3.4 + Java 21 -> HTTP -> MySQL 8.0.46")
    print("real delayed pulls after due",outcomes)
    print("scanner: missing 13 closed once; final closed 10/15; paid and not-due remain 7/11")


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    check_network()
    server,base,lib,mq=(Path(x).resolve() for x in sys.argv[1:])

    def exercise(config,_data):
        with TemporaryDirectory(prefix="checkout-rocketmq-") as directory:
            root=Path(directory)
            verify_stack(config,mq,root)
        assert not root.exists()
        print("temporary RocketMQ store, NameServer and Broker removed")

    main(server,base,lib,exercise=exercise)
