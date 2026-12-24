"""Compare live and late monitoring of the same terminal on an isolated broker."""
import argparse
import socket
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory

from verify import connected, expect, new_client, publish, run, take, terminal, wait_for


@contextmanager
def observe(port, topic, name):
    client = new_client(name)
    ack, events = Queue(), Queue()
    client.on_subscribe = lambda _, userdata, mid, reasons, props: ack.put(
        [reason.value for reason in reasons]
    )
    client.on_message = lambda _, userdata, msg: events.put(
        (msg.topic, msg.payload, msg.qos, msg.retain)
    )
    with connected(client, port):
        client.subscribe(topic, qos=1)
        expect(take(ack, name), [1], "monitor SUBACK")
        yield events


def compare(port, read_logs):
    for case, retained, planned, expected in [
        ("unretained-will", False, False, b"online"),
        ("retained-will", True, False, b"offline-unexpected"),
        ("planned-stop", True, True, b"maintenance"),
    ]:
        topic = f"warehouse/terminals/{case}/status"
        with observe(port, topic, "live-" + case) as live:
            device, session = terminal(case, topic, retain=retained)
            with connected(device, port, session):
                publish(device, topic, b"online", retain=True)
                expect(take(live, case), (topic, b"online", 1, False), "live online")
                if planned:
                    publish(device, topic, b"maintenance", retain=True)
                else:
                    device.socket().shutdown(socket.SHUT_RDWR)
                state = b"maintenance" if planned else b"offline-unexpected"
                expect(take(live, case), (topic, state, 1, False), "live status")
            if planned:
                wait_for(lambda: f"Received DISCONNECT from {case}" in read_logs(),
                         "planned disconnect")
            # Only subscribe after observing the Will or the planned disconnect.
            with observe(port, topic, "late-" + case) as late:
                expect(take(late, case), (topic, expected, 1, True), "late snapshot")
                print(f"{case} live={state.decode()} late={expected.decode()} retain=1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mosquitto", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="mqtt-snapshot-") as tmp:
        run(args.mosquitto.resolve(strict=True), Path(tmp), compare)
