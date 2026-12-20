"""Swap one of two shipping workers without changing the declared fleet size."""
from contextlib import ExitStack, contextmanager
import json
import math
from pathlib import Path
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_threshold import HOST, LAB, endpoint, exporter, serve


@contextmanager
def controller():
    # Synthetic control plane. Its clock and assignment are independent of
    # target discovery and scrapes. A paused producer keeps serving old bytes.
    state = {"east": "b", "paused": False}
    lock, stop = threading.Lock(), threading.Event()

    def confirm():
        with lock:
            if not state["paused"]:
                state["body"] = (
                    'shipment_latency_roster_size 2\n'
                    f'shipment_latency_roster_confirmed_seconds {int(time.time())}\n'
                    'shipment_latency_member{warehouse="west",worker="a"} 1\n'
                    f'shipment_latency_member{{warehouse="east",worker="{state["east"]}"}} 1\n'
                ).encode()

    def serve_snapshot():
        with lock:
            return state["body"]

    def update(**changes):
        with lock:
            state.update(changes)
        confirm()

    def tick():
        while not stop.wait(1):
            confirm()

    confirm()
    thread = threading.Thread(target=tick)
    thread.start()
    try:
        with endpoint(serve_snapshot) as source:
            yield source, update
    finally:
        stop.set()
        thread.join()


def discover(directory, servers, east):
    targets = [
        {"targets": [f"{HOST}:{servers[name].server_port}"],
         "labels": {"warehouse": warehouse, "instance": name}}
        for warehouse, name in (("west", "a"), ("east", east))
    ]
    draft = directory / "workers.tmp"
    draft.write_text(json.dumps(targets), encoding="utf-8")
    draft.replace(directory / "workers.json")


def configure(directory, roster):
    config = {
        "global": {"scrape_interval": "1s", "scrape_timeout": "800ms", "evaluation_interval": "1s"},
        "scrape_configs": [
            {"job_name": "shipment",
             "file_sd_configs": [{"files": ["workers.json"], "refresh_interval": "1s"}]},
            {"job_name": "shipment-roster",
             "static_configs": [{"targets": [f"{HOST}:{roster.server_port}"]}]},
        ],
        "rule_files": ["threshold.yml"],
    }
    (directory / "prometheus.yml").write_text(json.dumps(config), encoding="utf-8")
    rules = (LAB / "threshold.yml").read_text(encoding="utf-8")
    (directory / "threshold.yml").write_text(rules.replace("interval: 10s", "interval: 1s"),
                                             encoding="utf-8")


def exercise(url, update, replace):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"(rotating|fleet):shipment_latency:.*|up|shipment_latency_member"}'
             ' or label_replace(count(count_over_time(up{job="shipment"}[1m])),'
             ' "diagnostic", "seen_workers", "", ".*")')
    request = url + "query?" + urlencode({"query": query})
    start = time.monotonic()

    def wait(stage, declared, active, seen, ratio, fixed, timeout=30, hold_until=0):
        deadline = time.monotonic() + timeout
        consecutive = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "ready":
                    continue
                raise
            workers, members, values = {}, {}, {}
            for sample in samples:
                labels = sample["metric"]
                name = labels.get("diagnostic") or labels["__name__"]
                value = float(sample["value"][1])
                if name == "shipment_latency_member":
                    members[labels["worker"]] = value
                elif name == "up" and labels["job"] == "shipment":
                    workers[labels["instance"]] = value
                else:
                    values[name] = value

            complete = values.get("rotating:shipment_latency:complete1m")
            attempts = values.get("rotating:shipment_latency:attempts_per_second1m")
            actual = values.get("rotating:shipment_latency:within250ms_ratio1m")
            static = values.get("fleet:shipment_latency:within250ms_ratio1m")
            window = values.get("seen_workers")
            last = (members, workers, window, complete, attempts, actual, static)
            if time.monotonic() < hold_until and (complete == 1 or actual is not None or attempts is not None):
                raise AssertionError(f"published before retirement aged out: {last}")

            def near(value, expected):
                return value is None if expected is None else (
                    value is not None and abs(value - expected) < 0.002)

            ok = (values.get("up") == 1 and workers == {"a": 1, active: 1}
                  and members == {"a": 1, declared: 1} and window == seen
                  and complete == int(ratio is not None) and near(actual, ratio) and near(static, fixed)
                  and (attempts is None if ratio is None else
                       attempts is not None and abs(attempts - 110) < 1))
            consecutive = consecutive + 1 if ok else 0
            if consecutive >= 2:
                print(f"{stage} t={time.monotonic()-start:.0f}s declared={declared} "
                      f"active={active} seen={window:g} complete={complete:g} "
                      f"attempts/s={attempts} rotating={actual} fixed={static}", flush=True)
                return
        raise TimeoutError(f"{stage}: {last}")

    fast, slow = 109 / 110, 100 / 110
    wait("ready", "b", "b", 2, fast, fast, timeout=85)
    update(paused=True)
    wait("roster-expired", "b", "b", 2, None, fast, timeout=38)
    update(paused=False)
    wait("confirmed", "b", "b", 2, fast, fast)
    update(east="c")
    wait("wrong-worker", "c", "b", 2, None, fast)
    replace()
    hold = time.monotonic() + 50
    wait("old-samples", "c", "c", 3, None, None, hold_until=hold)
    wait("recovered", "c", "c", 2, slow, None, timeout=85, hold_until=hold)


def main():
    with ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        roster, update = stack.enter_context(controller())
        batches = {"a": [100] * 99 + [500], "b": [200] * 10, "c": [250] + [750] * 9}
        servers = {}
        for name, observations in batches.items():
            bounds = [100, 250, 500, math.inf] if name == "a" else [200, 250, 1000, math.inf]
            servers[name] = stack.enter_context(endpoint(exporter(bounds, observations, threading.Event())))
        discover(directory, servers, "b")
        configure(directory, roster)
        with serve(directory) as url:
            exercise(url, update, lambda: discover(directory, servers, "c"))


if __name__ == "__main__":
    main()
