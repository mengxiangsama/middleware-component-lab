"""Check real scrapes and rule outputs on loopback with synthetic queue depths."""
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parent / "prometheus-rules"))
from verify_coverage import HOST, endpoint, serve


def configure(directory, roster, worker):
    config = {
        "global": {"scrape_interval": "1s", "scrape_timeout": "800ms",
                   "evaluation_interval": "1s"},
        "rule_files": ["rules.yml"],
        "scrape_configs": [
            {"job_name": job, "static_configs": [{"targets": [f"{HOST}:{srv.server_port}"]}]}
            for job, srv in [("roster", roster), ("pending", worker)]
        ],
    }
    (directory / "prometheus.yml").write_text(json.dumps(config))
    rules = (LAB / "rules.yml").read_text()
    (directory / "rules.yml").write_text(rules.replace("interval: 1m", "interval: 1s"))


def exercise(url, worker):
    opener = build_opener(ProxyHandler({}))
    query = '{__name__=~"warehouse_worker:pending_.*|warehouse_pending_orders|up"}'
    path = url + "query?" + urlencode({"query": query})
    for stage, values, status in [
        ("empty", ["0"], "orders_checked"),
        ("negative", ["-1"], "metric_invalid"),
        ("fraction", ["1.5"], "metric_invalid"),
        ("nan", ["NaN"], "metric_invalid"),
        ("infinite", ["+Inf"], "metric_invalid"),
        ("duplicate", ["0", "0"], "metric_invalid"),
        ("absent", [], "metric_missing"),
        ("recovered", ["0"], "orders_checked"),
    ]:
        lines = ['warehouse_pending_orders{warehouse="hz",worker="b"} 5']
        for i, value in enumerate(values):
            lines.append(f'warehouse_pending_orders{{warehouse="hz",worker="a",source="{i}"}} {value}')
        payload = ("\n".join(lines) + "\n").encode()
        worker.metrics = lambda data=payload: data
        expected = sorted([("a", status, "0" if status == "orders_checked" else "1"),
                           ("b", "orders_checked", "5")])
        deadline = time.monotonic() + 20
        matches = 0
        while time.monotonic() < deadline:
            time.sleep(0.4)
            try:
                with opener.open(path, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503:
                    continue
                raise
            actual, raw, up = [], [], []
            for sample in samples:
                labels, value = sample["metric"], sample["value"][1]
                name = labels["__name__"]
                if name == "up":
                    up.append(value)
                elif name == "warehouse_pending_orders":
                    if labels["worker"] == "a":
                        raw.append(value)
                else:
                    actual.append((labels["worker"], name.split(":pending_")[1], value))
            if up == ["1", "1"] and sorted(raw) == sorted(values) and sorted(actual) == expected:
                matches += 1
                if matches >= 4:
                    print(stage, status, "b=5")
                    break
            else:
                matches = 0
        else:
            raise AssertionError(stage)


def handover(api, source, queue):
    """Keep the real two-minute hold while the roster changes labels."""
    opener = build_opener(ProxyHandler({}))

    def request(path):
        with opener.open(api + path, timeout=3) as response:
            return json.load(response)["data"]

    def wait_for(state, seconds, replicas, active=None):
        end = time.monotonic() + seconds
        selector = 'warehouse_expected_worker{worker="a",replica!=""}'
        while time.monotonic() < end:
            time.sleep(0.5)
            samples = request("query?" + urlencode({"query": selector}))["result"]
            if {s["metric"]["replica"] for s in samples} != set(replicas):
                continue
            alerts = request("alerts")["alerts"]
            if not state and not alerts:
                return
            if len(alerts) != 1:
                continue
            alert = alerts[0]
            if alert["labels"] != {"warehouse": "hz", "worker": "a", "severity": "ticket",
                                   "alertname": "WarehousePendingMetricMissing"}:
                raise AssertionError(alert)
            if active is not None and alert["activeAt"] != active:
                raise AssertionError("missing timer restarted")
            if alert["state"] == state:
                return alert["activeAt"]
        raise AssertionError((state, replicas))

    def publish(*replicas):
        payload = ''.join(
            f'warehouse_expected_worker{{warehouse="hz",worker="a",replica="{name}"}} 1\n'
            for name in replicas)
        source.metrics = lambda: (payload + 'warehouse_expected_worker{warehouse="hz",worker="b"} 1\n').encode()

    publish("old")
    queue.metrics = lambda: b'warehouse_pending_orders{warehouse="hz",worker="b"} 5\n'
    start = wait_for("pending", 15, ["old"])
    publish("old", "new")
    wait_for("pending", 15, ["old", "new"], start)
    publish("new")
    wait_for("pending", 15, ["new"], start)
    wait_for("firing", 135, ["new"], start)
    queue.metrics = lambda: (b'warehouse_pending_orders{warehouse="hz",worker="a"} 0\n'
                             b'warehouse_pending_orders{warehouse="hz",worker="b"} 5\n')
    wait_for(None, 15, ["new"], start)
    print("handover old -> both -> new: same activeAt, firing=1, recovered=0")


if __name__ == "__main__":
    roster = b'warehouse_expected_worker{warehouse="hz",worker="a"} 1\n' \
             b'warehouse_expected_worker{warehouse="hz",worker="b"} 1\n'
    with tempfile.TemporaryDirectory() as scratch, endpoint(lambda: roster) as source, endpoint() as queue:
        directory = Path(scratch)
        configure(directory, source, queue)
        with serve(directory) as api:
            exercise(api, queue)
            handover(api, source, queue)
