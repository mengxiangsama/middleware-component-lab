from contextlib import contextmanager
from collections import Counter
from pathlib import Path
from queue import Queue
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Event
from time import monotonic, sleep

import paho.mqtt.client as mqtt

TOPIC = "lab/warehouse/EAST/shipment/dispatched"
SHARED = "$share/indexers/" + TOPIC


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


@contextmanager
def broker(binary):
    with tempfile.TemporaryDirectory() as scratch, socket.socket() as reservation:
        root = Path(scratch)
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
        reservation.close()
        config = root / "broker.conf"
        config.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
        with (root / "broker.log").open("w+") as log:
            process = subprocess.Popen([binary, "-c", config], stdout=log, stderr=log)
            try:
                deadline = monotonic() + 5
                while monotonic() < deadline:
                    log.seek(0)
                    output = log.read()
                    check(process.poll() is None, output)
                    if " running" in output:
                        break
                    sleep(.025)
                else:
                    raise AssertionError("broker did not open the listener")
                yield port
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)


class Session:
    def __init__(self, name):
        self.name = name
        self.checkpoint = f"lab/fence/{name}"
        self.inbox = Queue()
        self.ready, self.subscribed, self.unsubscribed = Event(), Event(), Event()
        self.errors = []
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=f"lab-{name}", protocol=mqtt.MQTTv5)
        self.client = client
        client.on_connect = lambda _c, _u, _f, r, _p: self.ack(self.ready, [r])
        client.on_subscribe = lambda _c, _u, _m, r, _p: self.ack(self.subscribed, r)
        client.on_unsubscribe = lambda _c, _u, _m, r, _p: self.ack(self.unsubscribed, r)
        client.on_message = lambda _c, _u, m: self.inbox.put((m.topic, m.payload.decode()))

    def ack(self, event, reasons):
        self.errors.extend(str(reason) for reason in reasons if reason.is_failure)
        event.set()

    def wait(self, event):
        check(event.wait(3) and not self.errors, (self.name, self.errors, "ack absent"))

    @contextmanager
    def connected(self, port):
        self.client.connect("127.0.0.1", port, keepalive=10)
        self.client.loop_start()
        try:
            self.wait(self.ready)
            yield self
        finally:
            self.client.disconnect()
            self.client.loop_stop()

    def subscribe(self, task_filter):
        code, _ = self.client.subscribe([(task_filter, 1), (self.checkpoint, 1)])
        check(code == mqtt.MQTT_ERR_SUCCESS, code)
        self.wait(self.subscribed)

    def unsubscribe_group(self):
        code, _ = self.client.unsubscribe(SHARED)
        check(code == mqtt.MQTT_ERR_SUCCESS, code)
        self.wait(self.unsubscribed)

    def publish(self, topic, message):
        info = self.client.publish(topic, message, qos=1)
        info.wait_for_publish(timeout=3)
        check(info.is_published(), (topic, message, "PUBACK absent"))

    def receive_until(self, phase):
        items = []
        while True:
            topic, body = self.inbox.get(timeout=3)
            if topic == self.checkpoint:
                check(body == phase, (body, phase))
                return items
            check(topic == TOPIC, topic)
            items.append(body)


def verify(binary):
    with broker(binary) as port:
        with Session("publisher").connected(port) as publisher, Session("monitor").connected(port) as monitor, \
             Session("worker-b").connected(port) as b:
            monitor.subscribe(TOPIC)
            b.subscribe(SHARED)
            with Session("worker-a").connected(port) as a:
                a.subscribe(SHARED)
                ids = [f"S-{n}" for n in range(101, 109)]
                for item in ids:
                    publisher.publish(TOPIC, item)
                for session in (a, b, monitor):
                    publisher.publish(session.checkpoint, "batch-one")
                left = a.receive_until("batch-one")
                right = b.receive_until("batch-one")
                observed = monitor.receive_until("batch-one")
                check(Counter(left + right) == Counter(ids), (left, right))
                check(left and right and observed == ids, (left, right, observed))
                print(f"shared group A={len(left)} B={len(right)}; monitor={len(observed)}")
                a.unsubscribe_group()
            publisher.publish(TOPIC, "S-109")
            for session in (b, monitor):
                publisher.publish(session.checkpoint, "batch-two")
            check(b.receive_until("batch-two") == ["S-109"], "remaining worker did not receive S-109")
            check(monitor.receive_until("batch-two") == ["S-109"], "monitor did not receive S-109")
            print("after A unsubscribes: S-109 reaches the remaining worker and the monitor")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not (path := shutil.which(sys.argv[1])):
        raise SystemExit("usage: python verify.py /path/to/mosquitto")
    verify(path)
