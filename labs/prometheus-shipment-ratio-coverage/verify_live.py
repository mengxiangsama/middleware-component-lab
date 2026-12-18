"""Verify shipment ratios with real scrapes and the full two-minute range."""
import json
import math
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parent / "prometheus-rules"))
from verify_coverage import HOST, endpoint, serve


def worker(successes, export_error):
    scrapes = 0

    def metrics():
        nonlocal scrapes
        scrapes += 1
        text = '# TYPE shipment_requests_total counter\n'
        text += f'shipment_requests_total{{result="success"}} {successes * scrapes}\n'
        if export_error.is_set():
            text += f'shipment_requests_total{{result="error"}} {scrapes}\n'
        return text.encode()

    return metrics


def roster():
    return (b'shipment_expected_worker{warehouse="east",instance="a"} 1\n'
            b'shipment_expected_worker{warehouse="west",instance="b"} 1\n')


def configure(directory, source, east, west):
    def target(server, **labels):
        return {"targets": [f"{HOST}:{server.server_port}"], "labels": labels}

    config = {
        "global": {"scrape_interval": "1s", "scrape_timeout": "800ms", "evaluation_interval": "1s"},
        "rule_files": ["rules.yml"],
        "scrape_configs": [
            {"job_name": "roster", "honor_labels": True, "static_configs": [target(source)]},
            {"job_name": "shipment", "static_configs": [
                target(east, warehouse="east", instance="a"),
                target(west, warehouse="west", instance="b"),
            ]},
        ],
    }
    (directory / "prometheus.yml").write_text(json.dumps(config), encoding="utf-8")
    rules = (LAB / "rules.yml").read_text(encoding="utf-8")
    (directory / "rules.yml").write_text(rules.replace("interval: 1m", "interval: 1s"), encoding="utf-8")


def exercise(url, export_error):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"warehouse:shipping:.*|up|shipment_requests_total",'
             'warehouse=~"east|west"}')
    started = time.monotonic()

    def wait(stage, error, coverage, raw_ok, official, timeout=35):
        deadline = time.monotonic() + timeout
        consecutive = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(url + "query?" + urlencode({"query": query}), timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "missing":
                    continue
                raise
            values = {}
            for sample in samples:
                metric = sample["metric"]
                name = metric["__name__"].split(":")[-1]
                key = (metric["warehouse"], metric.get("result", name))
                values[key] = float(sample["value"][1])
            up = [values.get((w, "up")) for w in ("east", "west")]
            present = ("east", "error") in values
            fraction = values.get(("east", "coverage"))
            raw = values.get(("east", "raw_success_ratio2m"))
            shown = values.get(("east", "covered_success_ratio2m"))
            control = values.get(("west", "covered_success_ratio2m"))
            last = (up, present, fraction, raw, shown, control)
            ok = (up == [1, 1] and present == error and fraction == coverage
                  and raw is not None and raw_ok(raw)
                  and (shown is None if official is None else
                       shown is not None and math.isclose(shown, official))
                  and control is not None and math.isclose(control, 0.8))
            consecutive = consecutive + 1 if ok else 0
            if consecutive >= 2:
                print(f"{stage} t={time.monotonic() - started:.0f}s up={up} east.error={present} "
                      f"coverage={fraction} raw={raw:.6f} shown={shown} west={control}")
                return
        raise TimeoutError(f"{stage}: last observation {last}")

    wait("missing", False, 0, lambda x: x == 1, None)
    export_error.set()
    wait("warming", True, 0, lambda x: 0 < x < 1, None)
    wait("recovered", True, 1, lambda x: math.isclose(x, 0.9), 0.9, timeout=145)
    export_error.clear()
    wait("lost-again", False, 0, lambda x: 0 < x < 1, None)


def main():
    east_error, west_error = threading.Event(), threading.Event()
    west_error.set()
    with tempfile.TemporaryDirectory() as tmp, endpoint(roster) as source, \
            endpoint(worker(9, east_error)) as east, endpoint(worker(4, west_error)) as west:
        directory = Path(tmp)
        configure(directory, source, east, west)
        with serve(directory) as url:
            exercise(url, east_error)


if __name__ == "__main__":
    main()
