"""One Prometheus, three synthetic rosters and overlapping order endpoints on loopback."""
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_coverage import A, HOST, endpoint, prometheus
from verify_snapshot import snapshot

EAST = ("prod", "east")
WEST = ("prod", "west")
STAGE = ("stage", "east")
SCOPES = (EAST, WEST, STAGE)
TARGET = ("OrdersClusterTargetUnconfirmed", *EAST, A)
UNKNOWN = ("OrdersClusterRosterUnknown", *WEST, None)
# Control: a healthy instance in the other production cluster masks the missing one.
ENV_ONLY = """
orders:cluster_required{environment="prod",cluster="east"}
unless on (environment, instance) (up{job="orders"} == 1)
"""


def publish(directory, targets):
    groups = [
        {"labels": {"environment": env, "cluster": cluster, "instance": A},
         "targets": [f"{HOST}:{server.server_port}" for server in servers]}
        for (env, cluster), servers in targets.items() if servers
    ]
    draft = directory / "targets.tmp"
    draft.write_text(json.dumps(groups), encoding="utf-8")
    draft.replace(directory / "targets.json")


def configuration(sources):
    # Continue the orders job from verify_coverage.prometheus, then add the roster job.
    config = """
    relabel_configs:
      - source_labels: [__address__]
        target_label: scrape_target
  - job_name: orders-roster
    honor_labels: false
    static_configs:
"""
    for (env, cluster), source in sources.items():
        config += f"""      - targets: ["{HOST}:{source.server_port}"]
        labels: {{environment: {env}, cluster: {cluster}}}
"""
    return config


def exercise(url, directory, endpoints, replacement, sources, bodies):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def samples(query):
        return get("query?" + urlencode({"query": query}))["result"]

    def values(query):
        return sorted((row["metric"]["environment"], row["metric"]["cluster"],
                       float(row["value"][1])) for row in samples(query))

    def wait(east_up, west_source, alerts, since=None, east_retired=False, timeout=25):
        up = sorted([(*EAST, value) for value in east_up] + [(*WEST, 1), (*STAGE, 1)])
        rosters = [(*EAST, 1), (*WEST, west_source), (*STAGE, 1)]
        required = [(*STAGE, 1)]
        if west_source:
            required.append((*WEST, 1))
        if not east_retired:
            required.append((*EAST, 1))
        expected = up, rosters, rosters, sorted(required), alerts
        last = None
        matches = 0
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(.45)
            try:
                observed = values('up{job="orders",instance="orders-a",scrape_target!=""}')
                source_up = values('up{job="orders-roster"}')
                valid = values("orders:cluster_valid")
                members = values('orders:cluster_required{instance="orders-a"}')
                active = get("alerts")["alerts"]
            except HTTPError as exc:
                if exc.code == 503 and last is None and not since:
                    continue
                raise
            states, starts = {}, {}
            for item in active:
                labels = dict(item["labels"])
                key = (labels.pop("alertname"), labels.pop("environment"),
                       labels.pop("cluster"), labels.pop("instance", None))
                assert labels == {"severity": "page"} and key not in states, (key, labels)
                states[key], starts[key] = item["state"], item["activeAt"]
            for key, start in (since or {}).items():
                assert starts.get(key) == start, (key, start, starts)
            last = observed, source_up, valid, members, states
            matches = matches + 1 if last == expected else 0
            if matches >= 4:
                return starts
        raise TimeoutError(f"wanted {expected}, got {last}")

    east = endpoints[EAST][0]
    wait([1], 1, {})
    endpoints[EAST] = []
    publish(directory, endpoints)
    missing = wait([], 1, {TARGET: "pending"})
    assert not samples(ENV_ONLY)
    print("PASS east absent, west and stage healthy: environment-only misses, prod/east pending")

    # A different cluster loses its roster while the first incident is pending.
    sources[WEST].failing.set()
    started = wait([], 0, {TARGET: "pending", UNKNOWN: "pending"}, missing)
    for scope in SCOPES:
        bodies[scope] = snapshot(int(time.time()), 1, A)
    wait([], 0, {TARGET: "firing", UNKNOWN: "firing"}, started, timeout=150)
    assert not samples('orders:cluster_confirmed{environment="prod",cluster="west"}')
    for (name, env, cluster, _), start in started.items():
        query = (f'ALERTS{{alertname="{name}",alertstate="firing",'
                 f'environment="{env}",cluster="{cluster}"}}[3m]')
        series, = samples(query)
        delay = series["values"][0][0] - datetime.fromisoformat(start).timestamp()
        assert 119.999 <= delay < 121.001, (name, delay)
    print("PASS east missing and west roster 503 fire independently after 120s; stage clear")

    for scope in SCOPES:
        bodies[scope] = snapshot(int(time.time()), 1, A)
    sources[WEST].failing.clear()
    wait([], 1, {TARGET: "firing"}, missing)

    # Bring back only the failing endpoint before adding the healthy replacement.
    east.failing.set()
    endpoints[EAST] = [east]
    publish(directory, endpoints)
    wait([0], 1, {TARGET: "firing"}, missing)
    endpoints[EAST] = [east, replacement]
    publish(directory, endpoints)
    wait([0, 1], 1, {TARGET: "firing"}, missing)
    selector = '{environment="prod",cluster="east",instance="orders-a"}'
    assert values("orders:cluster_targets" + selector) == [(*EAST, 2)]
    assert not samples("orders:cluster_confirmed" + selector)
    duplicates = samples('up{job="orders"} and on (environment, cluster, instance) '
                         '(orders:cluster_targets > 1)')
    addresses = {row["metric"]["scrape_target"]: int(row["value"][1]) for row in duplicates}
    assert addresses == {f"{HOST}:{east.server_port}": 0, f"{HOST}:{replacement.server_port}": 1}
    east.failing.clear()
    wait([1, 1], 1, {TARGET: "firing"}, missing)
    assert not samples("orders:cluster_confirmed" + selector)
    print("PASS west restored; east 503 -> [0,1] -> [1,1]: one alert, same activeAt")

    endpoints[EAST] = [replacement]
    publish(directory, endpoints)
    wait([1], 1, {})
    assert values("orders:cluster_confirmed" + selector) == [(*EAST, 1)]
    bodies[EAST] = snapshot(int(time.time()), 0)
    wait([1], 1, {}, east_retired=True)
    assert values("orders:cluster_targets" + selector) == [(*EAST, 1)]
    assert not samples("orders:cluster_confirmed" + selector)
    print("PASS one healthy replacement clears east; retired address still up but no longer confirmed")
    endpoints[EAST] = []
    publish(directory, endpoints)
    wait([], 1, {}, east_retired=True)
    print("PASS approved east zero leaves west and stage required")


def main():
    if not __debug__:
        raise SystemExit("run without -O")
    with ExitStack() as stack:
        directory = Path(stack.enter_context(TemporaryDirectory(prefix="orders-cluster-")))
        bodies = {key: snapshot(int(time.time()), 1, A) for key in SCOPES}
        sources = {key: stack.enter_context(endpoint(lambda k=key: bodies[k])) for key in SCOPES}
        endpoints = {key: [stack.enter_context(endpoint())] for key in SCOPES}
        replacement = stack.enter_context(endpoint())
        publish(directory, endpoints)
        with prometheus(directory, "roster-cluster.yml", configuration(sources)) as url:
            exercise(url, directory, endpoints, replacement, sources, bodies)


if __name__ == "__main__":
    main()
