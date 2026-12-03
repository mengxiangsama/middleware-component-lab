"""Run the shipment visibility test against an isolated single Kafka broker."""

from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4


LAB = Path(__file__).resolve().parent
ROOT = LAB.parent.parent
KAFKA = "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f"


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_broker(name, port):
    environment = {
        "KAFKA_NODE_ID": "1",
        "KAFKA_PROCESS_ROLES": "broker,controller",
        "KAFKA_LISTENERS": "HOST://:9092,INTERNAL://127.0.0.1:29092,CONTROLLER://127.0.0.1:9093",
        "KAFKA_ADVERTISED_LISTENERS": f"HOST://127.0.0.1:{port},INTERNAL://127.0.0.1:29092",
        "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "KAFKA_INTER_BROKER_LISTENER_NAME": "INTERNAL",
        "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,HOST:PLAINTEXT,INTERNAL:PLAINTEXT",
        "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
        "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
        "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
        "KAFKA_TRANSACTION_STATE_LOG_NUM_PARTITIONS": "1",
        "KAFKA_AUTO_CREATE_TOPICS_ENABLE": "false",
        "KAFKA_HEAP_OPTS": "-Xms256m -Xmx512m",
    }
    command = ["docker", "run", "--detach", "--rm", "--name", name,
               "--publish", f"127.0.0.1:{port}:9092"]
    for key, value in environment.items():
        command.extend(["--env", f"{key}={value}"])
    subprocess.run([*command, KAFKA], check=True, stdout=subprocess.DEVNULL, timeout=600)


def wait_for_broker(name, port):
    deadline = monotonic() + 40
    while monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            sleep(0.3)
    subprocess.run(["docker", "logs", "--tail", "30", name], timeout=10)
    raise RuntimeError("Kafka did not open its listener within 40 seconds")


def main():
    name = "mcl-kafka-shipment-tx-" + uuid4().hex[:8]
    port = available_port()
    with TemporaryDirectory(prefix="mcl-kafka-shipment-tx-build-") as build:
        try:
            start_broker(name, port)
            wait_for_broker(name, port)
            subprocess.run([str(ROOT / "mvnw"), "-B", "-ntp", "-f", str(LAB / "pom.xml"),
                            f"-Dlab.bootstrap=127.0.0.1:{port}", f"-Dlab.buildDir={build}", "test"],
                           cwd=ROOT, check=True, timeout=120)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            subprocess.run(["docker", "logs", "--tail", "30", name], timeout=10)
            raise
        finally:
            subprocess.run(["docker", "stop", "--time", "5", name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)


if __name__ == "__main__":
    main()
