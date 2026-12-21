"""Exercise a warehouse rollup against two separate local inventory sources."""
import json
import math
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_frozen import worker
from verify_live import HOST, configure, endpoint, serve


# Each tuple is (successes, failures) per scrape. No target or roster entry
# exists for lost/green. Only the independent scope knows it should exist.
WORKERS = {
    "east": {"blue": (98, 0), "green": (1, 1)},
    "west": {"blue": (4, 1), "green": (0, 0)},
    "quiet": {"blue": (0, 0), "green": (0, 0)},
    "lost": {"blue": (1, 0)},
}


class Inventory:
    mode = "normal"

    def roster(self):
        now = int(time.time())
        rows = []
        for warehouse, clusters in WORKERS.items():
            for cluster in clusters:
                key = f'warehouse="{warehouse}",cluster="{cluster}"'
                rows.extend([
                    f'shipment_expected_worker{{{key},instance="a"}} 1',
                    f'shipment_roster_declared_workers{{{key}}} 1',
                    f'shipment_roster_confirmed_timestamp_seconds{{{key}}} {now}',
                ])
        if self.mode == "orphan":
            rows.append(f'shipment_roster_confirmed_timestamp_seconds{{warehouse="east",cluster="red"}} {now}')
        return ("\n".join(rows) + "\n").encode()

    def scope(self):
        mode = self.mode
        now = int(time.time())
        rows = []
        for warehouse in WORKERS:
            key = f'warehouse="{warehouse}"'
            members = ["blue", "green"]
            declared, confirmed = 2, now
            if warehouse == "east":
                if mode == "expired":
                    confirmed -= 180
                elif mode == "wrong":
                    members[1] = "red"
                elif mode in ("partial", "extra"):
                    members.pop()
                    if mode == "extra":
                        declared = 1  # A consistent list, but green is still reporting.
            rows.extend([
                f'shipment_scope_clusters{{{key}}} {declared}',
                f'shipment_scope_confirmed_timestamp_seconds{{{key}}} {confirmed}',
            ])
            rows.extend(f'shipment_required_cluster{{{key},cluster="{c}"}} 1' for c in members)
        return ("\n".join(rows) + "\n").encode()


def exercise(url, inventory, source):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"warehouse:shipping:(rollup_ready2m|rollup_success_ratio2m|scope_size)|'
             'cluster_warehouse:shipping:success_ratio2m|shipment_roster_confirmed_timestamp_seconds"}')
    request = url + "query?" + urlencode({"query": query})

    def wait(stage, timeout=35):
        deadline = time.monotonic() + timeout
        consecutive = 0
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "normal":
                    continue
                raise
            values = {}
            for sample in samples:
                m = sample["metric"]
                key = (m["warehouse"], m["__name__"].split(":")[-1], m.get("cluster"))
                if key in values:
                    raise ValueError(f"duplicate series: {key}")
                values[key] = float(sample["value"][1])

            def row(warehouse):
                return tuple(values.get((warehouse, name, None)) for name in
                             ("scope_size", "rollup_ready2m", "rollup_success_ratio2m"))

            east, west, quiet, lost = map(row, WORKERS)
            ok = all(math.isclose(values.get((w, "success_ratio2m", c), -1), ratio)
                     for w, c, ratio in [("east", "blue", 1), ("east", "green", 0.5),
                                         ("west", "blue", 0.8), ("lost", "blue", 1)])
            if stage == "offline":
                ok = ok and all(row(w) == (None, None, None) for w in WORKERS)
            else:
                ok = (ok and quiet == (2, 1, None) and lost == (2, 0, None)
                      and west[:2] == (2, 1) and math.isclose(west[2] or 0, 0.8))
                if stage == "normal":
                    # Scrape phases can differ in a partially filled 2m window.
                    ok = ok and east[:2] == (2, 1) and abs((east[2] or 0) - 0.99) < 0.002
                else:
                    size = {"wrong": 2, "extra": 1, "orphan": 2, "retired": 2}.get(stage)
                    ok = ok and east == (size, 0, None)
            red = ("east", "shipment_roster_confirmed_timestamp_seconds", "red") in values
            ok = ok and red == (stage == "orphan")
            consecutive = consecutive + 1 if ok else 0
            if consecutive == 2:
                print(f"{stage} east={east} west={west} quiet={quiet} lost={lost}")
                return
        raise TimeoutError(f"{stage}: {values}")

    wait("normal")
    for mode in ("wrong", "extra", "partial", "normal", "expired"):
        inventory.mode = mode
        wait(mode)
    source.failing.set()
    wait("offline")
    inventory.mode = "normal"
    source.failing.clear()
    wait("normal")
    inventory.mode = "orphan"
    wait("orphan")
    inventory.mode = "normal"
    wait("retired")
    wait("normal", timeout=155)


@contextmanager
def topology(overrides=None):
    """Share the independent roster, scope and two-cluster HTTP workers."""
    inventory = Inventory()
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        directory = Path(tmp)
        roster = stack.enter_context(endpoint(inventory.roster))
        source = stack.enter_context(endpoint(inventory.scope))
        targets = []
        servers = {}
        for warehouse, clusters in WORKERS.items():
            for cluster, (successes, failures) in clusters.items():
                outcomes = [True] * successes + [False] * failures
                metrics = (overrides or {}).get((warehouse, cluster))
                if metrics is None:
                    metrics = worker(outcomes, threading.Event())
                server = stack.enter_context(endpoint(metrics))
                servers[warehouse, cluster] = server
                targets.append({"targets": [f"{HOST}:{server.server_port}"],
                                "labels": {"warehouse": warehouse, "cluster": cluster, "instance": "a"}})
        configure(directory, roster, servers["east", "blue"], servers["west", "blue"])
        path = directory / "prometheus.yml"
        config = json.loads(path.read_text(encoding="utf-8"))
        jobs = config["scrape_configs"]
        next(job for job in jobs if job["job_name"] == "shipment")["static_configs"] = targets
        jobs.append({"job_name": "scope", "static_configs": [{"targets": [f"{HOST}:{source.server_port}"]}]})
        path.write_text(json.dumps(config), encoding="utf-8")
        with serve(directory) as url:
            yield url, inventory, source


def main():
    with topology() as (url, inventory, source):
        exercise(url, inventory, source)


if __name__ == "__main__":
    main()
