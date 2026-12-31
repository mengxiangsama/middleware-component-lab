"""Actual MQTT 5 replies, one silent cycle, then a planned maintenance race."""
from pathlib import Path
from queue import Queue
import sys
from tempfile import TemporaryDirectory

from probe import Probe
from restart import broker, PING, REPLY, STATUS
from snapshot import observe
from verify import connected, expect, new_client, publish, take, wait_for


def exercise(port):
    monitor = Probe(REPLY, interval=1.0, timeout=0.6)
    ready, requests = Queue(), Queue()
    device = new_client("scanner-7")
    device.on_subscribe = lambda c, u, mid, reasons, props: ready.put([r.value for r in reasons])
    device.on_message = lambda c, u, msg: requests.put((msg.topic, msg.payload, msg.retain))
    with (observe(port, STATUS, "status") as states, observe(port, REPLY, "answers") as replies,
          connected(device, port), connected(new_client("monitor"), port) as sender):
        device.subscribe(PING, qos=1)
        expect(take(ready, "subscribe"), [1], "probe subscription")

        def challenge():
            sent = []

            def tick():
                token = monitor.poll()
                if token:
                    sent.append(token)
                return bool(sent)

            wait_for(tick, "next probe")
            publish(sender, PING, sent[0])
            expect(take(requests, "probe"), (PING, sent[0], False), "delivery")
            expect(monitor.poll(), None, "no overlapping request")
            return sent[0]

        def reply(token, accepted):
            publish(device, REPLY, token)
            expect(monitor.accept(take(replies, "reply")), accepted, "accepted")

        expect(monitor.state(), "unknown", "initial")
        first = challenge()
        reply(first, True)
        reply(first, False)
        silent = challenge()
        expect(monitor.state(), "online", "previous proof within grace")
        wait_for(lambda: monitor.state() == "unknown", "missed deadline")
        reply(silent, False)
        third = challenge()
        reply(silent, False)
        expect(monitor.state(), "unknown", "late reply during retry")
        reply(third, True)
        expect(monitor.state(), "online", "recovered")
        fourth = challenge()
        publish(device, STATUS, b"maintenance", retain=True)
        expect(take(states, "planned stop"), (STATUS, b"maintenance", 1, False), "maintenance")
        monitor.maintenance(True)
        reply(fourth, False)
        monitor.reset()
        expect(monitor.state(), "maintenance", "maintenance survives reset")
        expect(monitor.poll(), None, "paused")
        monitor.maintenance(False)
        expect(monitor.state(), "unknown", "resume needs proof")
        reply(challenge(), True)
        expect(monitor.state(), "online", "resumed")
        monitor.reset()
        expect(monitor.state(), "unknown", "connection reset")
        print("probe online -> silence=unknown late=ignored retry=online duplicate=ignored")
        print("maintenance pending=cancelled reply=ignored resume=unknown fresh=online reset=unknown")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        with broker(str(Path(sys.argv[1]).resolve(strict=True)), Path(directory)) as (_, port):
            exercise(port)
