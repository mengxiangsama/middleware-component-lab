"""Run a single RocketMQ Broker with its own ports/files, and an isolated SQLite sink."""
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent

def check_network():
    devices = {s.split(":", 1)[0].strip()
               for s in Path("/proc/net/dev").read_text().splitlines()[2:]}
    if devices != {"lo"}:
        raise SystemExit("The Broker needs an isolated Linux network namespace with only loopback.")

def ports():
    for _ in range(20):
        with ExitStack() as stack:
            result = []
            for _ in range(3):
                sock = stack.enter_context(socket.socket())
                sock.bind(("127.0.0.1", 0))
                result.append(sock.getsockname()[1])
            fast = stack.enter_context(socket.socket())
            try:
                fast.bind(("127.0.0.1", result[1]-2))
            except OSError:
                continue
            return result
    raise RuntimeError("No free local ports for the broker and its listeners.")

def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(7)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(3)

def ready(proc, port):
    deadline = time.monotonic()+14
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1",port), timeout=.3):
                return
        except OSError:
            time.sleep(.12)
    raise RuntimeError(f"Test process did not bind {port} (exit={proc.poll()}).")

def interrupted(_signal, _frame):
    raise InterruptedError("Test stopped.")

def run(mq, deps, root, *, exercise=None):
    check_network()
    ns, bp, ha = ports()
    names = f"127.0.0.1:{ns}"
    root.mkdir()
    (root/"names.properties").write_text(f"bindAddress=127.0.0.1\nlistenPort={ns}\n")
    (root/"broker.properties").write_text(f"""namesrvAddr={names}
bindAddress=127.0.0.1
listenPort={bp}
haListenPort={ha}
brokerIP1=127.0.0.1
brokerName=isolated-canal
brokerClusterName=isolated-test
brokerId=0
brokerRole=ASYNC_MASTER
flushDiskType=ASYNC_FLUSH
storePathRootDir={root}/store
mappedFileSizeCommitLog=16777216
autoCreateTopicEnable=false
enableControllerMode=false
""")
    common = ["java", "-Xms96m", "-Xmx384m", "-XX:MaxDirectMemorySize=512m", "-XX:ActiveProcessorCount=3",
              "--add-opens=java.base/java.nio=ALL-UNNAMED", "--add-opens=java.base/sun.nio.ch=ALL-UNNAMED",
              f"-Duser.home={root}", f"-Djava.io.tmpdir={root}", f"-Drocketmq.home.dir={mq}",
              "-Djava.net.preferIPv4Stack=true"]
    cp = f"{mq}/conf:{mq}/lib/*"
    env = dict(os.environ, HOME=str(root))
    with ExitStack() as stack:
        logs = {}
        try:
            for label, clazz, port in [("names","org.apache.rocketmq.namesrv.NamesrvStartup",ns),
                                       ("broker","org.apache.rocketmq.broker.BrokerStartup",bp)]:
                out = stack.enter_context((root/f"{label}.log").open("w+"))
                logs[label] = out
                proc = subprocess.Popen(common+["-cp",cp,clazz,"-c",str(root/f"{label}.properties")],
                                        env=env, cwd=root, stdout=out, stderr=out)
                stack.callback(stop, proc)
                ready(proc, port)
            time.sleep(11)  # single broker's initial route advertisement
            if exercise is not None:
                exercise(root, common, cp, env, names, bp)
                return
            out = stack.enter_context((root/"client.log").open("w+"))
            logs["client"] = out
            subprocess.run(common+["-cp",f"{cp}:{deps}/*",str(HERE/"Replay.java"),names,str(bp),str(root/"sink.sqlite")],
                           env=env, cwd=root, stdout=out, stderr=out, check=True, timeout=75)
            out.seek(0)
            for line in out:
                if line.startswith(("Canal ", "SQLite ", "[first:", "PASS:")):
                    print(line.rstrip())
        except BaseException:
            for label, log in logs.items():
                log.seek(0)
                print(label, log.read()[-2500:], file=sys.stderr)
            raise

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    run(*(Path(p).resolve() for p in sys.argv[1:]))
