from contextlib import contextmanager
from pathlib import Path
from queue import Queue
import socket
import subprocess
import tempfile
from threading import Event
from time import monotonic, sleep
import uuid

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

TOPIC = "lab/warehouse/EAST/capacity"


@contextmanager
def broker(binary):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        conf = root / "broker.conf"
        conf.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
        with (root / "broker.log").open("w+") as log:
            process = subprocess.Popen([binary, "-c", str(conf)], stdout=log, stderr=log, text=True)
            try:
                deadline = monotonic() + 5
                while monotonic() < deadline:
                    log.seek(0)
                    output = log.read()
                    assert process.poll() is None, output
                    if "mosquitto version 2.0.22 running" in output:
                        break
                    sleep(.025)
                else:
                    raise AssertionError("broker not ready")
                yield port
            finally:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


@contextmanager
def connection(port):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="fixture-" + uuid.uuid4().hex, protocol=mqtt.MQTTv5)
    connected, subscribed, messages = Event(), Event(), Queue()
    errors = []

    def accept(event, reasons):
        errors.extend(str(reason) for reason in reasons if reason.is_failure)
        event.set()

    client.on_connect = lambda _c, _u, _f, reason, _p: accept(connected, [reason])
    client.on_subscribe = lambda _c, _u, _m, reasons, _p: accept(subscribed, reasons)
    client.on_message = lambda _c, _u, m: messages.put((m.payload, m.retain))
    client.connect("127.0.0.1", port, keepalive=10)
    client.loop_start()
    try:
        assert connected.wait(3) and not errors, errors
        yield client, (subscribed, messages, errors)
    finally:
        client.disconnect()
        client.loop_stop()


def publish(client, body, *, retain, expiry=None):
    prop = None
    if expiry is not None:
        prop = Properties(PacketTypes.PUBLISH)
        prop.MessageExpiryInterval = expiry
    info = client.publish(TOPIC, body, qos=1, retain=retain, properties=prop)
    info.wait_for_publish(timeout=3)
    assert info.is_published()


def fresh_subscription(port, publisher, expected):
    with connection(port) as (new, state):
        subscribed, messages, errors = state
        assert new.subscribe(TOPIC, qos=1)[0] == mqtt.MQTT_ERR_SUCCESS
        assert subscribed.wait(3) and not errors, errors
        if expected is not None:
            assert messages.get(timeout=3) == (expected, True)
        # In this broker's outbound order, a fresh live probe follows any retained snapshot.
        publish(publisher, b"probe", retain=False)
        assert messages.get(timeout=3) == (b"probe", False)
        assert messages.empty()


def verify(binary):
    with broker(binary) as port:
        with connection(port) as (publisher, _):
            publish(publisher, b'{"free":3}', retain=True)
            publish(publisher, b'{"free":1}', retain=True)
            fresh_subscription(port, publisher, b'{"free":1}')
            publish(publisher, b"", retain=True)
            fresh_subscription(port, publisher, None)
            publish(publisher, b'{"free":2}', retain=True, expiry=2)
            fresh_subscription(port, publisher, b'{"free":2}')
            sleep(2.4)
            fresh_subscription(port, publisher, None)
    print("retained latest snapshot; empty retained clears it; MQTT 5 expiry removes stale snapshot")


if __name__ == "__main__":
    from sys import argv
    if len(argv) != 2:
        raise SystemExit("usage: verify.py /path/to/mosquitto-2.0.22")
    verify(argv[1])
