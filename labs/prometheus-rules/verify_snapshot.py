"""Check empty, frozen and incomplete order rosters with a real Prometheus."""
import json
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_coverage import A, B, HOST, endpoint, prometheus, publish

UNKNOWN = "OrdersRosterSnapshotUnknown"
TARGET = "OrdersRosterTargetUnconfirmed"
VALID = "orders:roster_snapshot_valid"
STAMP = "orders_roster_verified_timestamp_seconds"
SIZE = "orders_roster_expected_count"


def snapshot(stamp, size, *members):
    rows = [f"{SIZE} {size}\n"]
    if stamp is not None:
        rows.append(f"{STAMP} {stamp}\n")
    rows.extend(f'orders_expected_instance{{order_instance="{key}"}} 1\n' for key in members)
    return "".join(rows).encode()


def exercise(url, directory, a, b, roster, body):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def samples(metric):
        return get("query?" + urlencode({"query": metric}))["result"]

    def values(metric):
        return [float(row["value"][1]) for row in samples(metric)]

    def wait(valid, stamp, size, members, alert=None, state=None,
             *, up=None, since=None, limit=25):
        up = {A: 1} if up is None else up
        expected_alerts = [(alert, B if alert == TARGET else None, state)] if alert else []
        expected = (up, [int(size is not None)], [] if stamp is None else [stamp],
                    [] if size is None else [size], sorted(members), [valid], expected_alerts)
        deadline = time.monotonic() + limit
        matches = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(0.4)
            try:
                targets = {row["metric"]["instance"]: int(row["value"][1])
                           for row in samples('up{job="orders"}')}
                source = values('up{job="orders-roster"}')
                ids = sorted(row["metric"]["order_instance"]
                             for row in samples('orders_expected_instance{job="orders-roster"}'))
                alerts = get("alerts")["alerts"]
                active = [(x["labels"]["alertname"], x["labels"].get("instance"), x["state"])
                          for x in alerts]
                last = (targets, source, values(STAMP), values(SIZE), ids, values(VALID), active)
            except HTTPError as error:
                if error.code == 503 and last is None and since is None:
                    continue  # API startup
                raise
            if since and (len(alerts) != 1 or alerts[0]["activeAt"] != since):
                raise AssertionError(f"incident restarted: {active}")
            matches = matches + 1 if last == expected else 0
            if matches >= 4:
                return alerts[0]["activeAt"] if alerts else None
        raise TimeoutError(f"wanted {expected}, got {last}")

    # Keep serving exactly the same bytes across the real age boundary.
    stamp = int(time.time())
    body[0] = snapshot(stamp, 0)
    wait(1, stamp, 0, ())
    frozen = int(time.time()) - 170
    body[0] = snapshot(frozen, 0)
    wait(1, frozen, 0, ())
    incident = wait(0, frozen, 0, (), UNKNOWN, "pending")
    wait(0, frozen, 0, (), UNKNOWN, "firing", since=incident, limit=145)
    print("PASS frozen empty HTTP=200 up=1 valid=1->0 unknown=pending->firing")

    body[0] = snapshot(frozen, 1, B)
    wait(0, frozen, 1, (B,), UNKNOWN, "firing", since=incident)
    body[0] = snapshot(None, 0)
    wait(0, None, 0, (), UNKNOWN, "firing", since=incident)
    future = int(time.time()) + 3600
    body[0] = snapshot(future, 0)
    wait(0, future, 0, (), UNKNOWN, "firing", since=incident)
    partial = int(time.time())
    body[0] = snapshot(partial, 2, A)
    wait(0, partial, 2, (A,), UNKNOWN, "firing", since=incident)
    roster.failing.set()
    wait(0, None, None, (), UNKNOWN, "firing", since=incident)
    print("PASS stale B / no time / future / only 1 of 2 / HTTP=503: same unknown activeAt")

    current = int(time.time())
    body[0] = snapshot(current, 2, A, B)
    roster.failing.clear()
    missing = wait(1, current, 2, (A, B), TARGET, "pending")
    wait(1, current, 2, (A, B), TARGET, "firing", since=missing, limit=145)
    print("PASS refreshed A+B discovery A: unknown cleared, only B pending->firing")
    b.failing.set()
    publish(directory, {A: a, B: b})
    wait(1, current, 2, (A, B), TARGET, "firing", up={A: 1, B: 0}, since=missing)
    b.failing.clear()
    wait(1, current, 2, (A, B), up={A: 1, B: 1})
    retired = int(time.time())
    body[0] = snapshot(retired, 0)
    wait(1, retired, 0, (), up={A: 1, B: 1})
    print("PASS B 503 same activeAt, B 200 clears; verified zero valid=1 alerts=0")


def main():
    body = [snapshot(int(time.time()), 0)]
    with (tempfile.TemporaryDirectory(prefix="orders-snapshot-") as tmp,
          endpoint() as a, endpoint() as b, endpoint(lambda: body[0]) as roster):
        directory = Path(tmp)
        publish(directory, {A: a})
        config = f"""
  - job_name: orders-roster
    static_configs:
      - targets: ["{HOST}:{roster.server_port}"]
"""
        with prometheus(directory, "roster-snapshot.yml", config) as url:
            exercise(url, directory, a, b, roster, body)


if __name__ == "__main__":
    main()
