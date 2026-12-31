"""Three MQTT scanners share a one-request budget. B misses two replies."""
from contextlib import ExitStack
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fleet import Fleet
from restart import broker
from snapshot import observe
from verify import connected, expect, new_client, publish, take


def exercise(port):
    roots = ["warehouse/terminals/" + key for key in "ABC"]
    a, b, c = roots
    fleet = Fleet(roots, batch=1, gap=0.08, interval=0.8, timeout=0.55, max_interval=2.4)
    sent = {root: [] for root in roots}
    with ExitStack() as stack:
        replies = stack.enter_context(observe(port, "warehouse/terminals/+/reply", "answers"))
        inbox = {root: stack.enter_context(observe(port, root + "/probe", root[-1])) for root in roots}
        sender = stack.enter_context(connected(new_client("dispatch"), port))
        radios = {root: stack.enter_context(connected(new_client("reply-" + root[-1]), port))
                  for root in roots}
        start = monotonic()
        previous = None
        while len(sent[b]) < 4:
            if monotonic() - start > 10:
                raise AssertionError("starved device")
            batch = fleet.poll()
            if not batch:
                sleep(0.005)
                continue
            expect(len(batch), 1, "batch cap")
            expect(fleet.poll(), [], "same tick")
            topic, token = batch[0]
            root = topic.rsplit("/", 1)[0]
            now = monotonic()
            if previous is not None and now - previous < 0.079:
                raise AssertionError("gap violated")
            previous = now
            sent[root].append(now)
            publish(sender, topic, token)
            expect(take(inbox[root], "probe"), (topic, token, 1, False), "routing")
            if root == b and len(sent[b]) <= 2:
                stale = token
                continue
            if root == b and len(sent[b]) == 3:
                expect(fleet.devices[b].state(), "unknown", "no response")
                for other in (a, c):
                    expect(fleet.devices[other].state(), "online", "healthy peer")
                for reply_topic, body in ((b + "/reply", stale), (a + "/reply", token)):
                    publish(sender, reply_topic, body)
                    expect(fleet.accept(take(replies, "old or misrouted")), False, "reject")
            publish(radios[root], root + "/reply", token)
            expect(fleet.accept(take(replies, "answer")), True, "fresh")

        first, second, third, fourth = sent[b]
        expect(second - first >= 1.59 and third - second >= 2.39, True, "backoff")
        expect(0.79 <= fourth - third < 1.6, True, "normal interval restored")
        for root in (a, c):
            expect(len(sent[root]) >= 5, True, "peer progress")
        expect(fleet.devices[b].state(), "online", "recovered")
        fleet.devices[c].maintenance(True)
        fleet.reset()
        expect([fleet.devices[r].state() for r in roots], ["unknown", "unknown", "maintenance"], "reset")
        print("MQTT scanners=3 batch=1 gap>=79ms A+C online while B silent")
        print("B retry>=1.59s then>=2.39s stale+wrong-topic rejected recovered<1.6s reset=unknown,unknown,maintenance")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        with broker(str(Path(sys.argv[1]).resolve(strict=True)), Path(directory)) as (_, port):
            exercise(port)
