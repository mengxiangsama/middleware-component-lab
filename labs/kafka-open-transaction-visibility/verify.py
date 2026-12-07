"""Start a disposable, loopback KRaft broker for the open transaction scenario."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def ports():
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


def run(kafka_home, root):
    broker, controller = ports()
    config = root / "server.properties"
    config.write_text(f"""node.id=1
process.roles=broker,controller
listeners=PLAINTEXT://127.0.0.1:{broker},CONTROLLER://127.0.0.1:{controller}
advertised.listeners=PLAINTEXT://127.0.0.1:{broker},CONTROLLER://127.0.0.1:{controller}
controller.listener.names=CONTROLLER
controller.quorum.bootstrap.servers=127.0.0.1:{controller}
inter.broker.listener.name=PLAINTEXT
offsets.topic.replication.factor=1
offsets.topic.num.partitions=3
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
transaction.state.log.num.partitions=3
auto.create.topics.enable=false
log.dirs={root / "data"}
""")
    env = dict(os.environ, LOG_DIR=str(root / "logs"), KAFKA_HEAP_OPTS="-Xms128m -Xmx384m")
    storage = kafka_home / "bin/kafka-storage.sh"
    cluster = subprocess.check_output([storage, "random-uuid"], text=True, env=env,
                                      timeout=15).strip()
    subprocess.run([storage, "format", "-t", cluster, "-c", config, "--standalone"],
                   env=env, check=True, timeout=25)
    log_path = root / "broker.log"
    with log_path.open("w") as log:
        proc = subprocess.Popen([kafka_home / "bin/kafka-server-start.sh", config],
                                env=env, stdout=log, stderr=log)
        try:
            deadline = monotonic() + 18
            while monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("isolated Kafka broker exited")
                try:
                    with socket.create_connection(("127.0.0.1", broker), timeout=.4):
                        break
                except OSError:
                    sleep(.10)
            else:
                raise RuntimeError("isolated listener timed out")
            # Java asserts cluster ID before the first write.
            subprocess.run(["java", "-cp", f"{kafka_home}/libs/*",
                            Path(__file__).with_name("Verify.java"), f"127.0.0.1:{broker}", cluster],
                           env=env, check=True, timeout=75)
        except Exception:
            print("\n".join(log_path.read_text().splitlines()[-20:]), file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def stop(_signum, _frame):
    raise SystemExit("interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify.py /path/to/kafka_2.13-4.4.0")
    with TemporaryDirectory(prefix="kafka-open-lso-") as directory:
        tmp = Path(directory)
        run(Path(sys.argv[1]).resolve(strict=True), tmp)
    assert not tmp.exists()
