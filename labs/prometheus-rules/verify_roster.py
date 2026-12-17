"""Verify independent expected membership against real Prometheus file discovery."""
import json
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_coverage import A, B, HOST, endpoint, prometheus, publish

C = "orders-c"
TARGET = "OrdersRosterTargetUnconfirmed"
SOURCE = "OrdersExpectedRosterUnavailable"


def exercise(directory, url, a, b, c, roster, desired):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def query(expression):
        return get("query?" + urlencode({"query": expression}))["result"]

    def wait(up, members, expected, healthy=True, timeout=25):
        end = time.monotonic() + timeout
        streak = 0
        while time.monotonic() < end:
            time.sleep(0.35)
            actual_up = {row["metric"]["instance"]: int(row["value"][1])
                         for row in query('up{job="orders"}')}
            present = {row["metric"]["instance"] for row in query(
                'orders_expected_instance{job="orders-roster"} == 1')}
            source = [int(row["value"][1]) for row in query('up{job="orders-roster"}')]
            alerts = get("alerts")["alerts"]
            actual_alerts = {(row["labels"]["alertname"], row["labels"].get("instance"),
                              row["state"]): row["activeAt"] for row in alerts}
            last = (actual_up, present, source, set(actual_alerts))
            if last == (up, set(members), [int(healthy)], set(expected)):
                streak += 1
                if streak == 4:
                    return actual_alerts
            else:
                streak = 0
        raise AssertionError(f"coverage did not reach expectation: {last}")

    wait({A: 1, B: 1}, (A, B), ())
    desired[0] = (A, B, C)
    wait({A: 1, B: 1}, (A, B, C), ((TARGET, C, "pending"),))
    firing = ((TARGET, C, "firing"),)
    original = wait({A: 1, B: 1}, (A, B, C), firing, timeout=145)
    print("PASS desired A,B,C discovery A,B: only C firing")
    desired[0] = (B, C)
    assert wait({A: 1, B: 1}, (B, C), firing) == original
    publish(directory, {B: b})
    assert wait({B: 1}, (B, C), firing) == original
    print("PASS retire A before discovery catches up: no A alert; C retains activeAt")
    c.failing.set()
    publish(directory, {B: b, C: c})
    assert wait({B: 1, C: 0}, (B, C), firing) == original
    c.failing.clear()
    wait({B: 1, C: 1}, (B, C), ())
    print("PASS C discovered with HTTP 503, then 200: only successful scrape clears C")
    roster.failing.set()
    wait({B: 1, C: 1}, (), ((SOURCE, None, "pending"),), healthy=False)
    print("PASS independent roster HTTP 503: dedicated unknown-coverage alert pending")
    roster.failing.clear()
    wait({B: 1, C: 1}, (B, C), ())
    desired[0] = ()
    wait({B: 1, C: 1}, (), ())
    print("PASS authoritative empty 200 is not the same as roster HTTP 503")


def main():
    desired = [(A, B)]

    def sample():
        rows = [f'orders_expected_instance{{order_instance="{name}"}} 1\n'
                for name in desired[0]]
        return "".join(rows).encode()

    with (tempfile.TemporaryDirectory(prefix="orders-roster-") as tmp,
          endpoint() as a, endpoint() as b, endpoint() as c, endpoint(sample) as roster):
        directory = Path(tmp)
        publish(directory, {A: a, B: b})
        config = f"""
  - job_name: orders-roster
    static_configs:
      - targets: ["{HOST}:{roster.server_port}"]
    metric_relabel_configs:
      - source_labels: [order_instance]
        regex: (.+)
        target_label: instance
      - action: labeldrop
        regex: order_instance
"""
        with prometheus(directory, "roster.yml", config) as url:
            exercise(directory, url, a, b, c, roster, desired)


if __name__ == "__main__":
    main()
