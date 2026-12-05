"""Verify two subscription groups against an isolated RocketMQ 5.5.1."""
from contextlib import ExitStack, closing
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def available_ports():
    with ExitStack() as stack:
        socks = [stack.enter_context(socket.socket()) for _ in range(3)]
        for sock in socks:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in socks]


def wait_listen(process, port, label):
    deadline = monotonic() + 13
    while monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{label} process exited")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.4):
                return
        except OSError:
            sleep(.08)
    raise RuntimeError(f"{label} listener did not start")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def run(distro, root):
    namesrv, broker, ha = available_ports()
    # RocketMQ derives the fast-listener port as listenPort - 2.
    if broker - 2 in (namesrv, ha):
        raise RuntimeError("reserved ports conflict with the Broker fast listener")
    with closing(socket.socket()) as adjacent:
        adjacent.bind(("127.0.0.1", broker - 2))
    cluster = "warehouse-local-" + secrets.token_hex(5)
    ns_conf = root / "namesrv.properties"
    broker_conf = root / "broker.properties"
    ns_conf.write_text(f"""listenPort={namesrv}
bindAddress=127.0.0.1
kvConfigPath={root / "namesrv-kv.json"}
configStorePath={root / "namesrv-runtime.properties"}
""")
    store = root / "store"
    broker_conf.write_text(f"""listenPort={broker}
bindAddress=127.0.0.1
haListenPort={ha}
brokerClusterName={cluster}
brokerName=warehouse-lab-broker
brokerId=0
brokerIP1=127.0.0.1
brokerIP2=127.0.0.1
namesrvAddr=127.0.0.1:{namesrv}
brokerRole=ASYNC_MASTER
flushDiskType=ASYNC_FLUSH
enablePropertyFilter=true
autoCreateTopicEnable=false
autoCreateSubscriptionGroup=true
storePathRootDir={store}
storePathCommitLog={store / "commitlog"}
mappedFileSizeCommitLog=16777216
mappedFileSizeConsumeQueue=600000
""")
    java = ["java", "-Xms128m", "-Xmx512m", "-XX:MaxDirectMemorySize=384m",
            f"-Duser.home={root}", f"-Drocketmq.client.logRoot={root / 'client-logs'}",
            f"-Drocketmq.home.dir={distro}", "-cp", f"{distro}/conf:{distro}/lib/*"]
    env = dict(os.environ, ROCKETMQ_HOME=str(distro))
    with ExitStack() as stack:
        def start(label, main, conf):
            log = stack.enter_context((root / f"{label}.log").open("w"))
            proc = subprocess.Popen([*java, main, "-c", conf], cwd=root, env=env,
                                    stdout=log, stderr=log)
            stack.callback(stop, proc)
            return proc
        try:
            n = start("namesrv", "org.apache.rocketmq.namesrv.NamesrvStartup", ns_conf)
            wait_listen(n, namesrv, "NameServer")
            b = start("broker", "org.apache.rocketmq.broker.BrokerStartup", broker_conf)
            wait_listen(b, broker, "Broker")
            with (root / "client.log").open("w") as out:
                subprocess.run([*java, Path(__file__).with_name("Verify.java"), f"127.0.0.1:{namesrv}",
                                f"127.0.0.1:{broker}", cluster], cwd=root, env=env,
                               timeout=35, check=True, stdout=out, stderr=out)
            summary = [line for line in (root / "client.log").read_text().splitlines()
                       if line.startswith("all=[A,B,C,D]; SQL92=")]
            assert len(summary) == 1, summary
            print(summary[0])
        except Exception:
            for label in ("namesrv", "broker", "client"):
                log_path = root / f"{label}.log"
                if log_path.exists():
                    print(f"{label}:\n" + "\n".join(log_path.read_text().splitlines()[-14:]),
                          file=sys.stderr)
            raise


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify.py /path/to/rocketmq-all-5.5.1-bin-release")
    with TemporaryDirectory(prefix="rocketmq-body-metadata-") as path:
        root = Path(path)
        run(Path(sys.argv[1]).resolve(strict=True), root)
    assert not root.exists()
