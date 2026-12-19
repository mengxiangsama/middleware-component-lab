"""Real Prometheus scrapes of a frozen, then repaired, error counter."""
import json
import math
from pathlib import Path
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_live import configure, endpoint, roster, serve


def worker(outcomes, frozen):
    # The HTTP fixture is single-threaded. A real exporter needs a coherent
    # snapshot of the completion ledger and the two published counters.
    completed = successes = failures = exported_errors = 0

    def metrics():
        nonlocal completed, successes, failures, exported_errors
        for succeeded in outcomes:
            completed += 1
            if succeeded:
                successes += 1
            else:
                failures += 1
        if not frozen.is_set():
            exported_errors = failures
        gap = completed - successes - exported_errors
        return (
            "# TYPE shipment_completed_total counter\n"
            f"shipment_completed_total {completed}\n"
            "# TYPE shipment_requests_total counter\n"
            f'shipment_requests_total{{result="success"}} {successes}\n'
            f'shipment_requests_total{{result="error"}} {exported_errors}\n'
            "# TYPE shipment_result_gap gauge\n"
            f"shipment_result_gap {gap}\n"
        ).encode()

    return metrics


def exercise(url, frozen):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"warehouse:shipping:.*|up|shipment_requests_total|'
             'shipment_completed_total|shipment_result_gap",warehouse=~"east|west"}')
    request = url + "query?" + urlencode({"query": query})
    start = time.monotonic()

    def wait(stage, timeout=30):
        deadline = time.monotonic() + timeout
        consecutive = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "frozen":
                    continue
                raise
            warehouses = {"east": {}, "west": {}}
            for sample in samples:
                labels = sample["metric"]
                name = labels.get("result", labels["__name__"].split(":")[-1])
                row = warehouses[labels["warehouse"]]
                if name in row:
                    raise ValueError(f"duplicate metric {name}")
                row[name] = float(sample["value"][1])

            east, west = warehouses["east"], warehouses["west"]
            gap = east.get("shipment_result_gap")
            legacy = east.get("covered_success_ratio2m")
            checked = east.get("verified_success_ratio2m")
            coverage = east.get("balanced_coverage2m")
            last = warehouses
            ok = (
                east.get("up") == west.get("up") == 1
                and east.get("coverage") == 1
                and west.get("verified_success_ratio2m") == 1
                and legacy is not None and gap is not None
                and east["shipment_completed_total"] == east["success"] + east["error"] + gap
            )
            if stage == "frozen":
                ok = ok and gap > 0 and east["error"] == 0 and legacy == 1
            elif stage == "catch-up":
                ok = ok and gap == 0 and east["error"] > 0 and 0 < legacy < 1
            elif stage == "recovered":
                ok = ok and gap == 0 and math.isclose(legacy, 0.9)
            else:
                ok = ok and gap > 0 and east["error"] > 0
            if stage == "recovered":
                ok = ok and coverage == 1 and checked is not None and math.isclose(checked, 0.9)
            else:
                ok = ok and coverage == 0 and checked is None
            consecutive = consecutive + 1 if ok else 0
            if consecutive >= 2:
                print(f"{stage} t={time.monotonic() - start:.0f}s gap={gap:g} "
                      f"covered={legacy:.6f} balanced={coverage:g} verified={checked} west=1")
                return
        raise TimeoutError(f"{stage}: last observation {last}")

    wait("frozen")
    frozen.clear()
    wait("catch-up")
    wait("recovered", timeout=155)
    frozen.set()
    wait("frozen-again")


def main():
    frozen = threading.Event()
    frozen.set()
    with tempfile.TemporaryDirectory() as tmp, endpoint(roster) as source, \
            endpoint(worker([True] * 9 + [False], frozen)) as east, \
            endpoint(worker([True] * 10, threading.Event())) as west:
        directory = Path(tmp)
        configure(directory, source, east, west)
        with serve(directory) as url:
            exercise(url, frozen)


if __name__ == "__main__":
    main()
