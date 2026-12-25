"""Compare live and late monitoring of the same terminal on an isolated broker."""
import argparse
import socket
import time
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
    overlap(port, separate=False)
    overlap(port, separate=True)
    resume(port, read_logs, fast=True)
    resume(port, read_logs, fast=False)
    expired_session(port, read_logs)


def overlap(port, *, separate):
    """The control plane has assigned generation 2 to the replacement connection."""
    case = "scoped" if separate else "shared"
    root = f"warehouse/terminals/{case}"
    previous = f"{root}/1/status" if separate else f"{root}/status"
    current = f"{root}/2/status" if separate else previous
    old, old_session = terminal(case + "-1", previous, retain=True)
    new, new_session = terminal(case + "-2", current, retain=True)

    with observe(port, root + "/#", case + "-audit") as audit:
        with connected(old, port, old_session), connected(new, port, new_session):
            publish(old, previous, b"online", retain=True)
            expect(take(audit, case), (previous, b"online", 1, False), "old online")
            publish(new, current, b"online", retain=True)
            expect(take(audit, case), (current, b"online", 1, False), "replacement online")
            # Old socket loss is detected only after the replacement is active.
            old.socket().shutdown(socket.SHUT_RDWR)
            expect(take(audit, case), (previous, b"offline-unexpected", 1, False), "old Will")
            expect(new.is_connected(), True, "replacement still connected")
            with observe(port, current, case + "-late") as late:
                expected = b"online" if separate else b"offline-unexpected"
                expect(take(late, case), (current, expected, 1, True), "after old Will")
                new.socket().shutdown(socket.SHUT_RDWR)
                expect(take(late, case), (current, b"offline-unexpected", 1, False), "current Will")
            with observe(port, current, case + "-restart") as restart:
                expect(take(restart, case), (current, b"offline-unexpected", 1, True), "final snapshot")
            print(f"{case} replacement=connected after-old-will={expected.decode()} "
                  "after-current-loss=offline-unexpected")


def resume(port, read_logs, *, fast):
    name = "resume-fast" if fast else "resume-late"
    topic = f"warehouse/terminals/{name}/status"
    delay = 3 if fast else 1
    offline = (topic, b"offline-unexpected", 1, False)
    with observe(port, topic, name + "-live") as live:
        old, session = terminal(name, topic, retain=True, delay=delay)
        with connected(old, port, session, expected_session=False):
            publish(old, topic, b"online", retain=True)
            expect(take(live, name), (topic, b"online", 1, False), "initial status")
            start = time.monotonic()
            old.socket().shutdown(socket.SHUT_RDWR)
        wait_for(lambda: f"Client {name} closed its connection." in read_logs(), "old TCP close")
        if not fast:
            expect(take(live, name), offline, "old Will already published")
        new, session = terminal(name, topic, retain=True)
        with connected(new, port, session, clean_start=False, expected_session=True):
            if fast:
                expect(time.monotonic() - start < delay, True, "resume within Will delay")
            publish(new, topic, b"online", retain=True)
            expect(take(live, name), (topic, b"online", 1, False), "resumed status")
            if fast:
                # A marker after the old deadline catches an intervening stale Will.
                time.sleep(delay + 2)
                publish(new, topic, b"online-check")
                expect(take(live, name), (topic, b"online-check", 1, False), "no old Will")
            with observe(port, topic, name + "-late") as late:
                expect(take(late, name), (topic, b"online", 1, True), "retained after resume")
            new.socket().shutdown(socket.SHUT_RDWR)
            expect(take(live, name), offline, "replacement Will")
        with observe(port, topic, name + "-final") as final:
            expect(take(final, name), (topic, b"offline-unexpected", 1, True), "final status")
        print(f"{name} session-present=1 old-will={int(not fast)} snapshot=online next-loss=offline")


def expired_session(port, read_logs):
    name = "expired-session"
    topic = f"warehouse/terminals/{name}/status"
    delay = 10
    with observe(port, topic, name + "-live") as live:
        old, session = terminal(name, topic, retain=True, delay=delay, expiry=1)
        with connected(old, port, session, expected_session=False):
            publish(old, topic, b"online", retain=True)
            expect(take(live, name), (topic, b"online", 1, False), "initial status")
            start = time.monotonic()
            old.socket().shutdown(socket.SHUT_RDWR)
        expect(take(live, name), (topic, b"offline-unexpected", 1, False), "early Will")
        with observe(port, topic, name + "-late") as late:
            expect(take(late, name), (topic, b"offline-unexpected", 1, True), "expired snapshot")
        new, session = terminal(name, topic, retain=True)
        with connected(new, port, session, clean_start=False, expected_session=False):
            expect(time.monotonic() - start < delay, True, "new session before Will deadline")
            wait_for(lambda: f"Expiring client {name} due to timeout." in read_logs(),
                     "broker session expiry")
            publish(new, topic, b"online", retain=True)
            expect(take(live, name), (topic, b"online", 1, False), "fresh session online")
            with observe(port, topic, name + "-final") as final:
                expect(take(final, name), (topic, b"online", 1, True), "fresh snapshot")
        print("expired-session early-will=1 retained=offline reconnect-before-delay=1 "
              "session-present=0 refreshed=online")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mosquitto", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="mqtt-snapshot-") as tmp:
        run(args.mosquitto.resolve(strict=True), Path(tmp), compare)
