import argparse
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties


HOST = "127.0.0.1"
FILTER = "warehouse/terminals/+/status"
DELAY_SECONDS = 1


def new_client(client_id):
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                       protocol=mqtt.MQTTv5, reconnect_on_failure=False)


@contextmanager
def connected(client, port, properties=None, *, clean_start=True, expected_session=None):
    acknowledgments = Queue()
    client.on_connect = lambda _, userdata, flags, reason, props: acknowledgments.put(
        (reason, flags.session_present)
    )
    client.connect(HOST, port, keepalive=10, clean_start=clean_start, properties=properties)
    client.loop_start()
    try:
        reason, present = take(acknowledgments, "CONNACK")
        expect(reason.is_failure, False, f"CONNECT {reason}")
        if expected_session is not None:
            expect(present, expected_session, "CONNACK session present")
        yield client
    finally:
        if client.is_connected():
            client.disconnect()
        client.loop_stop()


def terminal(client_id, topic, *, retain=False, delay=DELAY_SECONDS, expiry=60):
    client = new_client(client_id)
    will = Properties(PacketTypes.WILLMESSAGE)
    will.WillDelayInterval = delay
    client.will_set(topic, b"offline-unexpected", qos=1, retain=retain, properties=will)
    session = Properties(PacketTypes.CONNECT)
    session.SessionExpiryInterval = expiry
    return client, session


def take(queue, label):
    try:
        return queue.get(timeout=6)
    except Empty as exc:
        raise RuntimeError(f"Timed out waiting for {label}") from exc


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def publish(client, topic, payload, *, retain=False):
    publication = client.publish(topic, payload, qos=1, retain=retain)
    publication.wait_for_publish(timeout=5)
    expect(publication.is_published(), True, f"PUBACK for {topic}")


def watch(port, read_logs):
    observer = new_client("warehouse-monitor")
    subscribed = Queue()
    messages = Queue()
    observer.on_subscribe = lambda _, userdata, mid, reasons, props: subscribed.put(
        [reason.value for reason in reasons]
    )
    observer.on_message = lambda _, userdata, message: messages.put(
        (message.topic, message.payload, message.qos, message.retain)
    )
    with connected(observer, port) as monitor:
        monitor.subscribe(FILTER, qos=1)
        expect(take(subscribed, "monitor SUBACK"), [1], "subscription QoS")

        scheduled_id = "terminal-maintenance"
        scheduled_topic = f"warehouse/terminals/{scheduled_id}/status"
        device, properties = terminal(scheduled_id, scheduled_topic)
        with connected(device, port, properties) as active:
            publish(active, scheduled_topic, b"online")
            expect(take(messages, "maintenance terminal online"), (scheduled_topic, b"online", 1, False),
                   "maintenance terminal status")

        wait_for(lambda: f"Received DISCONNECT from {scheduled_id}" in read_logs(),
                 "broker log for normal DISCONNECT")
        print(f"{scheduled_id}: online, then normal DISCONNECT accepted by broker")

        lost_id = "terminal-network-loss"
        lost_topic = f"warehouse/terminals/{lost_id}/status"
        device, properties = terminal(lost_id, lost_topic)
        with connected(device, port, properties) as active:
            publish(active, lost_topic, b"online")
            expect(take(messages, "network-loss terminal online"), (lost_topic, b"online", 1, False),
                   "network-loss terminal status")
            transport = active.socket()
            if transport is None:
                raise RuntimeError("Terminal has no connected socket")
            transport.shutdown(socket.SHUT_RDWR)
            expect(take(messages, "Last Will after socket loss"),
                   (lost_topic, b"offline-unexpected", 1, False), "Last Will")
        expect(f"Received DISCONNECT from {lost_id}" in read_logs(), False,
               "abrupt close has no MQTT DISCONNECT")
        print(f"{lost_id}: socket closed, monitor received offline-unexpected at QoS 1")

        check_topic = "warehouse/terminals/monitor-check/status"
        publish(monitor, check_topic, b"check-complete")
        expect(take(messages, "verification marker"), (check_topic, b"check-complete", 1, False),
               "monitor sequence")
        print("Monitor received the verification marker with no maintenance-terminal Will")


def wait_for(ready, label):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    raise RuntimeError(f"Timed out waiting for {label}")


def run(executable, directory, scenario=watch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind((HOST, 0))
        port = reservation.getsockname()[1]
    config = directory / "mosquitto.conf"
    config.write_text(
        f"listener {port} {HOST}\n"
        "allow_anonymous true\n"
        "persistence false\n"
        "connection_messages true\n"
        "log_dest stdout\n"
        "log_type all\n",
        encoding="utf-8",
    )
    log = directory / "broker.log"

    def read_logs():
        return log.read_text(encoding="utf-8")

    with log.open("w", encoding="utf-8") as output:
        broker = subprocess.Popen([str(executable), "-c", str(config)],
                                  stdout=output, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: "mosquitto version" in read_logs() and " running" in read_logs(),
                     "Mosquitto to start its listener")
            print(f"broker pid={broker.pid}")
            scenario(port, read_logs)
        except Exception:
            print(read_logs(), file=sys.stderr)
            raise
        finally:
            broker.terminate()
            try:
                broker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                broker.kill()
                broker.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mosquitto", type=Path, help="path to the native Mosquitto executable")
    args = parser.parse_args()
    executable = args.mosquitto.expanduser().resolve(strict=True)
    with TemporaryDirectory(prefix="mosquitto-warehouse-will-") as temporary:
        run(executable, Path(temporary))


if __name__ == "__main__":
    main()
