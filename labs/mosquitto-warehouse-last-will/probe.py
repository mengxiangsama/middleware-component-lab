"""One scanner and one serialized monitor event loop. Never infer availability from PUBACK."""
from math import isfinite
from secrets import token_hex
from time import monotonic


class Probe:
    def __init__(self, reply_topic, *, interval, timeout, max_interval=None):
        if not (0 < timeout < interval and isfinite(interval)):
            raise ValueError("require finite interval longer than reply timeout")
        self.limit = interval if max_interval is None else max_interval
        if not isfinite(self.limit) or self.limit < interval:
            raise ValueError("maximum interval below normal interval")
        self.topic = reply_topic
        self.interval = interval
        self.timeout = timeout
        self._maintenance = False
        self.reset()

    def reset(self):
        """Invalidate evidence on disconnect. Only schedule again after subscriptions are ready."""
        self._pending = None
        self._spacing = self.interval
        self._due = self._deadline = self._valid_until = 0

    def maintenance(self, enabled):
        self.reset()
        self._maintenance = enabled

    def state(self):
        if self._maintenance:
            return "maintenance"
        return "online" if monotonic() < self._valid_until else "unknown"

    def poll(self):
        now = monotonic()
        if self._pending is not None and now >= self._deadline:
            self._pending = None
            self._spacing = min(self.limit, 2 * self._spacing)
            self._due = self._sent + self._spacing
        if self._maintenance or now < self._due:
            return None
        self._pending = token_hex(16).encode()
        self._sent = now
        self._due = now + self.interval
        self._deadline = now + self.timeout
        return self._pending

    def accept(self, message):
        topic, body, _, retained = message
        if (self._pending is None or topic != self.topic or retained
                or body != self._pending or monotonic() >= self._deadline):
            return False
        self._pending = None
        self._spacing = self.interval
        # Bind freshness to the send schedule. A late tick cannot extend availability.
        self._valid_until = self._due + self.timeout
        return True
