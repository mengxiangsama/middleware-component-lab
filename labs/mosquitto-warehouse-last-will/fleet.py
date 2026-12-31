"""Round-robin dispatch on one monitor event loop, with a bounded burst per tick."""
from collections import deque
from math import isfinite
from time import monotonic

from probe import Probe


class Fleet:
    def __init__(self, roots, *, batch, gap, interval, timeout, max_interval):
        self.order = deque(roots)
        if not self.order or len(set(self.order)) != len(self.order):
            raise ValueError("expected distinct device roots")
        if type(batch) is not int or batch < 1 or not isfinite(gap) or gap <= 0:
            raise ValueError("invalid batch or gap")
        self.batch, self.gap = batch, gap
        self.next_tick = 0
        self.devices = {root: Probe(root + "/reply", interval=interval, timeout=timeout,
                                    max_interval=max_interval) for root in self.order}

    def poll(self):
        now = monotonic()
        if now < self.next_tick:
            return []
        self.next_tick = now + self.gap
        outgoing = []
        for _ in range(len(self.order)):
            root = self.order[0]
            self.order.rotate(-1)
            token = self.devices[root].poll()
            if token is not None:
                outgoing.append((root + "/probe", token))
                if len(outgoing) == self.batch:
                    break
        return outgoing

    def accept(self, message):
        root, _, _ = message[0].rpartition("/")
        device = self.devices.get(root)
        return device is not None and device.accept(message)

    def reset(self):
        for device in self.devices.values():
            device.reset()
