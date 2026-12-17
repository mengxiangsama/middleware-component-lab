"""Compare equal order instance IDs across two synthetic environments on loopback."""
import json
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_coverage import A, HOST, endpoint, prometheus
from verify_snapshot import snapshot

TARGET = "OrdersEnvTargetUnconfirmed"
UNKNOWN = "OrdersEnvRosterUnknown"
VALID = "orders:env_roster_valid"
# Deliberately wrong control: stage/orders-a can erase prod/orders-a.
NAME_ONLY = """
label_replace(orders_expected_instance{job="orders-roster",environment="prod"},
              "instance", "$1", "order_instance", "(.+)")
unless on (instance) (up{job="orders"} == 1)
"""


def publish(directory, **targets):
    groups = [{"targets": [f"{HOST}:{server.server_port}"],
               "labels": {"environment": env, "instance": A}}
              for env, server in targets.items()]
    draft = directory / "targets.tmp"
    draft.write_text(json.dumps(groups), encoding="utf-8")
    draft.replace(directory / "targets.json")


def exercise(url, directory, prod, stage, stage_source, bodies):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def samples(query):
        return get("query?" + urlencode({"query": query}))["result"]

    def values(query):
        return sorted((row["metric"]["environment"], int(row["value"][1]))
                      for row in samples(query))

    def wait(prod_up, stage_up, stage_valid, incidents, since=None, timeout=25):
        targets = [("stage", 1)]
        if prod_up is not None:
            targets.insert(0, ("prod", prod_up))
        expected = (targets, [("prod", 1), ("stage", stage_up)],
                    [("prod", 1), ("stage", stage_valid)], incidents)
        deadline = time.monotonic() + timeout
        matches = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(.4)
            try:
                up = values('up{job="orders",instance="orders-a"}')
                sources = values('up{job="orders-roster"}')
                valid = values(VALID)
                alerts = get("alerts")["alerts"]
            except HTTPError as exc:
                if exc.code == 503 and last is None and not since:
                    continue
                raise
            active = {}
            starts = {}
            for item in alerts:
                labels = item["labels"]
                key = (labels["alertname"], labels["environment"], labels.get("instance"))
                assert key not in active and labels["severity"] == "page"
                active[key] = item["state"]
                starts[key] = item["activeAt"]
            for key, start in (since or {}).items():
                assert starts.get(key) == start, (key, start, starts)
            last = up, sources, valid, active
            matches = matches + 1 if last == expected else 0
            if matches >= 4:
                return starts
        raise TimeoutError(f"wanted {expected}, got {last}")

    target = (TARGET, "prod", A)
    unknown = (UNKNOWN, "stage", None)
    wait(1, 1, 1, {})
    publish(directory, stage=stage)
    prod_start = wait(None, 1, 1, {target: "pending"})
    assert len(samples('orders_expected_instance{job="orders-roster",environment="prod",order_instance="orders-a"}')) == 1
    assert not samples(NAME_ONLY)
    print("PASS stage A up, prod A absent: name-only misses, prod A pending")

    stage_source.failing.set()
    both = {target: "pending", unknown: "pending"}
    starts = wait(None, 0, 0, both, prod_start)
    bodies["stage"] = snapshot(int(time.time()) - 600, 1, A)
    stage_source.failing.clear()
    wait(None, 1, 0, both, starts)
    # Renew the same prod membership while its incident is pending.
    bodies["prod"] = snapshot(int(time.time()), 1, A)
    wait(None, 1, 0, {target: "firing", unknown: "firing"}, starts, timeout=145)
    for key, start in starts.items():
        name, env, _ = key
        query = f'ALERTS{{alertname="{name}",alertstate="firing",environment="{env}"}}[3m]'
        series, = samples(query)
        delay = series["values"][0][0] - datetime.fromisoformat(start).timestamp()
        assert 119.999 <= delay < 121.001, (key, delay)
    print("PASS stage roster 503 -> stale 200: stage unknown and prod A fire after 120s each")

    # The synthetic authority approves a new snapshot, first for stage, then for prod.
    bodies["stage"] = snapshot(int(time.time()), 1, A)
    wait(None, 1, 1, {target: "firing"}, prod_start)
    bodies["prod"] = snapshot(int(time.time()), 1, A)
    prod.failing.set()
    publish(directory, prod=prod, stage=stage)
    wait(0, 1, 1, {target: "firing"}, prod_start)
    assert not samples(NAME_ONLY)
    print("PASS stage recovered, prod A rejoined HTTP=503: only prod firing, same activeAt")
    prod.failing.clear()
    wait(1, 1, 1, {})
    print("PASS prod A HTTP=200: both environments covered, alerts=0")

    # An approved scale-to-zero must not erase the other environment's roster.
    bodies["prod"] = snapshot(int(time.time()), 0)
    publish(directory, stage=stage)
    wait(None, 1, 1, {})
    assert values("orders:env_roster_ids") == [("prod", 0), ("stage", 1)]
    print("PASS prod retired: valid zero, stage still expects A, alerts=0")


def main():
    if not __debug__:
        raise SystemExit("run without -O")
    bodies = {env: snapshot(int(time.time()), 1, A) for env in ("prod", "stage")}
    with (tempfile.TemporaryDirectory(prefix="orders-env-") as tmp,
          endpoint() as prod, endpoint() as stage,
          endpoint(lambda: bodies["prod"]) as prod_source,
          endpoint(lambda: bodies["stage"]) as stage_source):
        directory = Path(tmp)
        publish(directory, prod=prod, stage=stage)
        config = f"""
  - job_name: orders-roster
    honor_labels: false
    static_configs:
      - targets: ["{HOST}:{prod_source.server_port}"]
        labels: {{environment: prod}}
      - targets: ["{HOST}:{stage_source.server_port}"]
        labels: {{environment: stage}}
"""
        with prometheus(directory, "roster-environment.yml", config) as url:
            exercise(url, directory, prod, stage, stage_source, bodies)


if __name__ == "__main__":
    main()
