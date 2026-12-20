"""Wallet API adapter and a single active tab with serialized UI callbacks."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import Lock

import pymysql

from live_page import RefreshRequired, live_page


class WalletAPI:
    """One process. The caller supplies a trusted session identity and account."""

    def __init__(self, cfg, *, limit=20, capacity=1024):
        if capacity < 1:
            raise ValueError("positive cursor capacity required")
        self.cfg, self.limit, self.capacity = cfg, limit, capacity
        self.lock = Lock()
        self.states = OrderedDict()

    def _remember(self, session, more):
        if more is None:
            return None
        with self.lock:
            key = token_urlsafe(24)
            self.states[key] = (session, more)
            if len(self.states) > self.capacity:
                self.states.popitem(last=False)
            return key

    def _lookup(self, session, account, tab, key):
        with self.lock:
            record = self.states.get(key)
        # Retry is allowed. Never pop on a read or accept client-supplied seek fields.
        if record is None or record[0] != session:
            raise RefreshRequired()
        state = record[1]
        if (state.account, state.tab) != (account, tab):
            raise RefreshRequired()
        return state

    def get(self, session, account, path, cursor):
        parts = path.split("/")
        if (len(parts) not in (3, 4) or parts[:2] != ["", "wallet"]
                or parts[2] not in ("available", "history")
                or (len(parts) == 4 and parts[3] != "next")):
            return 404, {"error": "UNKNOWN_ROUTE"}
        tab = parts[2]
        if len(parts) == 3 and cursor is not None:
            return 400, {"error": "UNEXPECTED_CURSOR"}
        try:
            previous = self._lookup(session, account, tab, cursor) if len(parts) == 4 else None
            page = live_page(self.cfg, account, tab, previous=previous, limit=self.limit)
        except RefreshRequired:
            return 409, {"error": "REFRESH_REQUIRED"}
        except pymysql.MySQLError:
            return 503, {"error": "UNAVAILABLE"}
        return 200, {"available": page.available, "history": page.history,
                     "items": page.items, "cursor": self._remember(session, page.more)}


@dataclass(frozen=True)
class Request:
    session: str
    tab: str
    cursor: str | None


class WalletView:
    """Keep the original request object in the callback, even across identical retries."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.pending = self.scope = self.cursor = self.totals = None
        self.items = []

    def first(self, session, tab):
        self.clear()
        self.scope = (session, tab)
        self.pending = Request(session, tab, None)
        return self.pending

    def more(self):
        if self.cursor is None:
            raise ValueError("no next page")
        self.pending = Request(*self.scope, self.cursor)
        return self.pending

    def receive(self, request, status, body):
        # Check before processing errors too: a stale 409 must not erase a new page.
        if self.pending is None or self.pending is not request:
            return "ignored"
        self.pending = None
        if status == 409 and body.get("error") == "REFRESH_REQUIRED":
            self.clear()
            return "refresh"
        if status != 200:
            return "retry" if status == 503 else "error"
        self.items.extend(body["items"])
        self.totals = (body["available"], body["history"])
        self.cursor = body["cursor"]
        return "applied"


class BoundedWalletView(WalletView):
    """Allow one automatic restart per visit, even across successful page loads."""

    def clear(self):
        super().clear()
        self.notice = None

    def first(self, session, tab):
        # Only an explicit open, switch or manual refresh gets a fresh allowance.
        self._can_restart = True
        return super().first(session, tab)

    def receive(self, request, status, body):
        outcome = super().receive(request, status, body)
        if outcome != "refresh":
            return outcome  # Includes stale and already consumed responses.
        if request.cursor is None or not self._can_restart:
            self.notice = "券包发生变化，请稍后手动刷新"
            return "paused"
        self._can_restart = False
        super().first(request.session, request.tab)  # Do not reset on automatic reload.
        return "reloading"  # Dispatch the new pending request once.
