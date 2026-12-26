"""Restart only a child Mosquitto and verify a fresh terminal probe."""
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from secrets import token_hex
import signal
import socket
import subprocess
import sys
from time import monotonic
from tempfile import TemporaryDirectory

from snapshot import observe
from verify import HOST, connected, expect, new_client, publish, take, terminal, wait_for

ROOT = "warehouse/terminals/scanner-7"
STATUS = ROOT + "/status"
PING = ROOT + "/probe"
REPLY = ROOT + "/reply"


@contextmanager
def broker(executable, root):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    config = root / "restart.conf"
    config.write_text(f"listener {port} {HOST}\nallow_anonymous true\n"
                      f"persistence true\npersistence_location {root}/\n"
                      "autosave_interval 0\nlog_dest stdout\n")
    log = root / "broker.log"
    with log.open("w") as output:
        child = subprocess.Popen([executable, "-c", str(config)],
                                 stdout=output, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: child.poll() is None and " running" in log.read_text(), "broker")
            print(f"broker pid={child.pid}")
            yield child, port
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def classify(message, pending, deadline, current="unknown"):
    topic, body, qos, retained = message
    if pending and monotonic() < deadline and topic == REPLY and not retained and body == pending:
        return "online", None
    return current, pending


def exercise(executable, root):
    with broker(executable, root) as (child, port):
        device, session = terminal("scanner-7", STATUS, retain=True, expiry=0)
        with connected(device, port, session):
            publish(device, STATUS, b"online", retain=True)
            child.send_signal(signal.SIGUSR1)
            wait_for(lambda: (root / "mosquitto.db").is_file(), "saved snapshot")
            child.kill()
            expect(child.wait(timeout=5), -signal.SIGKILL, "crash")

    with broker(executable, root) as (_, port):
        pending = token_hex(16).encode()
        deadline = monotonic() + 10
        with observe(port, STATUS, "dashboard") as states, observe(port, REPLY, "answers") as replies:
            old = take(states, "restored snapshot")
            expect(old, (STATUS, b"online", 1, True), "restored")
            expect(classify(old, pending, deadline), ("unknown", pending), "before reconnect")
            device, session = terminal("scanner-7", STATUS, retain=True, expiry=0)
            ready, requests = Queue(), Queue()
            device.on_subscribe = lambda c, u, mid, reasons, props: ready.put([r.value for r in reasons])
            device.on_message = lambda c, u, msg: requests.put((msg.topic, msg.payload, msg.retain))
            with connected(device, port, session), connected(new_client("probe"), port) as sender:
                device.subscribe(PING, qos=1)
                expect(take(ready, "probe SUBACK"), [1], "probe subscription")
                publish(device, REPLY, b"earlier-probe")
                expect(classify(take(replies, "late reply"), pending, deadline), ("unknown", pending), "old reply")
                publish(sender, PING, pending)
                topic, body, retained = take(requests, "challenge")
                expect((topic, body, retained), (PING, pending, False), "request")
                publish(device, REPLY, body)
                fresh = take(replies, "fresh reply")
                expect(classify(fresh, pending, 0), ("unknown", pending), "expired window")
                state, pending = classify(fresh, pending, deadline)
                expect((state, pending), ("online", None), "fresh reply")
                publish(device, REPLY, body)
                expect(classify(take(replies, "duplicate"), pending, deadline, state), ("online", None), "consumed probe")
                publish(device, STATUS, b"maintenance", retain=True)
                expect(take(states, "maintenance"), (STATUS, b"maintenance", 1, False), "planned stop")
            print("restart retained=online before=unknown old=ignored expired=ignored fresh=online duplicate=ignored stop=maintenance")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(str(Path(sys.argv[1]).resolve(strict=True)), Path(directory))
