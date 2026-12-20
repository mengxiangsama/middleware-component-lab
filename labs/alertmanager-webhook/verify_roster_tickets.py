"""Observe a real resolved notification while the approved target is still absent."""
from contextlib import ExitStack, closing, contextmanager
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from queue import Queue
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.parse import urlencode

from roster_tickets import TARGET, UNKNOWN, confirmed, reconcile, record
from verify_tickets import HOST, QuietHandler, manager, opener, require, wait_up
from verify_coverage import A, B, endpoint, prometheus, publish
from verify_authority import TARGET_RELABEL, frame


SOURCE = "orders-authority-local"


@contextmanager
def receiver(path, events):
    class Handler(QuietHandler):
        def do_POST(self):
            if self.path != "/webhook":
                return self.send_error(404)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            record(path, SOURCE, body)
            self.send_response(204)
            self.end_headers()
            events.put(body)

    with ThreadingHTTPServer((HOST, 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def state(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("""SELECT instance,state,review_after,successful_scrape
                             FROM roster_incident ORDER BY instance""").fetchall()


def expect(events, name, status, timeout=35):
    msg = events.get(timeout=timeout)
    alert, = msg["alerts"]
    actual = (alert["labels"]["alertname"], alert["labels"].get("instance"), alert["status"])
    require(actual == (name, B if name == TARGET else None, status), actual)
    return msg


def result(url, expr):
    with opener.open(url + "query?" + urlencode({"query": expr}), timeout=3) as response:
        return json.load(response)["data"]["result"]


def observe(url, valid, expected, alerts, differences=0, check_c=False):
    deadline = time.monotonic() + 20
    consecutive = 0
    while time.monotonic() < deadline:
        with opener.open(url + "alerts", timeout=3) as response:
            active = json.load(response)["data"]["alerts"]
        flags = result(url, "orders:roster_authority_valid")
        diff = result(url, "orders:roster_members_mismatch:count")
        actual = ([x["value"][1] for x in flags], set(confirmed(url)),
                  {(x["labels"]["alertname"], x["state"]) for x in active},
                  [x["value"][1] for x in diff])
        wanted = ([str(valid)], expected, alerts, [str(differences)])
        # A failed scrape and an A/C response can both have two differences.
        # Wait for positive evidence of C instead of reusing the previous 503 samples.
        c_seen = not check_c or [row["value"][1] for row in result(
            url, 'orders_expected_instance{job="orders-authority",order_instance="orders-c"}'
        )] == ["1"]
        consecutive = consecutive + 1 if actual == wanted and c_seen else 0
        if consecutive == 3:
            return
        time.sleep(.45)
    raise TimeoutError((actual, valid, expected, alerts))


def overlap(root, url, db, a, b, replacement, phase):
    """Keep the episode and ticket unchanged until a single target succeeds."""
    def active_since():
        with opener.open(url + "alerts", timeout=3) as response:
            alert, = json.load(response)["data"]["alerts"]
        labels = alert["labels"]
        require((labels["alertname"], labels["instance"], alert["state"]) == (TARGET, B, phase),
                labels)
        require("scrape_target" not in labels, labels)
        return alert["activeAt"]

    since, before = active_since(), state(db)
    old, new = [f"{HOST}:{server.server_port}" for server in (b, replacement)]
    groups = [
        {"labels": {"instance": A}, "targets": [f"{HOST}:{a.server_port}"]},
        {"labels": {"instance": B}, "targets": [old, new]},
    ]
    draft = root / "targets.tmp"
    draft.write_text(json.dumps(groups), encoding="utf-8")
    draft.replace(root / "targets.json")

    pairs = [("0", "1"), ("1", "1")]
    if phase == "firing":
        # Retire both addresses only after both fail. Staleness is per series.
        pairs.append(("0", "0"))
    for old_status, new_status in pairs:
        for server, value in ((b, old_status), (replacement, new_status)):
            if value == "1":
                server.failing.clear()
            else:
                server.failing.set()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            rows = result(url, 'up{job="orders",instance="orders-b"}')
            values = {x["metric"]["scrape_target"]: x["value"][1] for x in rows}
            if len(rows) == 2 and values == {old: old_status, new: new_status}:
                break
            time.sleep(.3)
        else:
            raise TimeoutError(values)
        observe(url, 1, {A}, {(TARGET, phase)})
        require(active_since() == since, "episode restarted")
        require(reconcile(db, SOURCE, url) == 0 and state(db) == before, "ambiguous recovery")
        print(f"PASS B up={old_status}/{new_status}, same {phase}, no B proof, ticket {before[-1][1]}",
              flush=True)


def main():
    events = Queue()
    roster, approved = [8, A, B], [8, A, B]
    with TemporaryDirectory(prefix="orders-review-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        db = root / "tickets.sqlite"
        a, b = stack.enter_context(endpoint()), stack.enter_context(endpoint())
        replacement = stack.enter_context(endpoint())
        live = stack.enter_context(endpoint(lambda: frame(*roster)))
        authority = stack.enter_context(endpoint(lambda: frame(*approved)))
        port = stack.enter_context(receiver(db, events))
        alerting = stack.enter_context(manager(root, port))
        publish(root, {A: a, B: b})
        config = f"""{TARGET_RELABEL}
  - job_name: orders-roster
    static_configs:
      - targets: ["{HOST}:{live.server_port}"]
  - job_name: orders-authority
    static_configs:
      - targets: ["{HOST}:{authority.server_port}"]
{alerting}"""
        url = stack.enter_context(prometheus(root, "roster-authority.yml", config))
        wait_up(url, {A: 1, B: 1})
        observe(url, 1, {A, B}, set())
        publish(root, {A: a})
        wait_up(url, {A: 1})
        observe(url, 1, {A}, {(TARGET, "pending")})
        print("PASS B absent, A healthy, B pending", flush=True)
        first = expect(events, TARGET, "firing", 165)
        require(state(db) == [(B, "open", None, None)], state(db))
        print("PASS B firing via Alertmanager, one open ticket", flush=True)

        # The two scrapes are independent. Make the failed target visible first.
        b.failing.set()
        publish(root, {A: a, B: b})
        wait_up(url, {A: 1, B: 0})
        observe(url, 1, {A}, {(TARGET, "firing")})
        overlap(root, url, db, a, b, replacement, "firing")
        publish(root, {A: a})
        wait_up(url, {A: 1})
        observe(url, 1, {A}, {(TARGET, "firing")})
        require(events.empty(), "unexpected delivery before approval failure")
        authority.failing.set()
        end = expect(events, TARGET, "resolved")
        require(first["alerts"][0]["startsAt"] == end["alerts"][0]["startsAt"], "episode")
        wait_up(url, {A: 1})
        observe(url, 0, set(), {(UNKNOWN, "pending")}, differences=2)
        pending, = state(db)
        require(pending[:2] == (B, "review") and pending[2] and pending[3] is None, pending)
        require(reconcile(db, SOURCE, url) == 0, "closed on resolved")
        print("PASS approval HTTP 503, B still absent, B resolved, unknown pending, review held",
              flush=True)
        b.failing.clear()
        replacement.failing.clear()
        publish(root, {A: a, B: b})
        wait_up(url, {A: 1, B: 1})
        observe(url, 0, set(), {(UNKNOWN, "pending")}, differences=2)
        require(reconcile(db, SOURCE, url) == 0 and state(db) == [pending], "invalid approval")
        print("PASS B up=1 but approval unavailable, no closure", flush=True)
        unknown = expect(events, UNKNOWN, "firing", 160)
        require([row[:2] for row in state(db)] == [(None, "unknown"), (B, "review")], state(db))
        print("PASS unknown firing tracked separately, B still in review", flush=True)

        approved[:] = [8, A, "orders-c"]
        authority.failing.clear()
        observe(url, 0, set(), {(UNKNOWN, "firing")}, differences=2, check_c=True)
        require([row["value"][1] for row in result(url, 'up{job="orders-authority"}')] == ["1"],
                "authority still down")
        require(reconcile(db, SOURCE, url) == 0 and state(db)[1] == pending, "same size mismatch")
        print("PASS approved C observed in place of B, both lists size 2, review held", flush=True)
        roster[:] = approved[:] = [9, A]
        recovery = expect(events, UNKNOWN, "resolved")
        require(unknown["alerts"][0]["startsAt"] == recovery["alerts"][0]["startsAt"], "source")
        wait_up(url, {A: 1, B: 1})
        observe(url, 1, {A}, set())
        require(reconcile(db, SOURCE, url) == 0 and state(db)[1] == pending, "retired B")
        print("PASS approved removal: B still scraped but no longer required, no auto-close",
              flush=True)
        b.failing.set()
        wait_up(url, {A: 1, B: 0})
        roster[:] = approved[:] = [10, A, B]
        observe(url, 1, {A}, {(TARGET, "pending")})
        require(reconcile(db, SOURCE, url) == 0 and state(db)[1] == pending, "closed on roster")
        print("PASS wrong member rejected; roster recovered but B HTTP 503, review held", flush=True)
        overlap(root, url, db, a, b, replacement, "pending")
        publish(root, {A: a, B: replacement})
        wait_up(url, {A: 1, B: 1})
        observe(url, 1, {A, B}, set())
        require(reconcile(db, SOURCE, url) == 1, "missing positive evidence")
        final = state(db)
        require([row[:2] for row in final] == [(None, "ended"), (B, "closed")], final)
        require(final[1][3] > final[1][2] == pending[2], "old scrape")
        address = f"{HOST}:{replacement.server_port}"
        raw, = result(url, 'up{job="orders",instance="orders-b",scrape_target="' + address + '"}[20s]')
        success = [stamp for stamp, value in raw["values"] if value == "1"]
        require(final[1][3] in success, "proof does not match a real successful scrape")
        print("PASS ticket evidence matched a raw up=1 scrape timestamp", flush=True)
        for old in (end, first, unknown, recovery):
            record(db, SOURCE, old)
        require(reconcile(db, SOURCE, url) == 0 and state(db) == final, "replay")
        print("PASS approved B with a newer successful scrape closed once; replay unchanged")


if __name__ == "__main__":
    main()
