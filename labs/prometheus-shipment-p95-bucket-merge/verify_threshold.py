"""Exercise a rolling change of classic histogram buckets on loopback."""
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


def exporter(boundaries, observations, omit_threshold):
    # Record the same synthetic batch at each scrape, even while a bucket
    # is hidden. The east batch includes an observation exactly at 250 ms.
    counts = {upper: 0 for upper in boundaries}
    total = duration_ms = 0

    def metrics():
        nonlocal total, duration_ms
        total += len(observations)
        duration_ms += sum(observations)
        lines = ["# TYPE shipment_duration_seconds histogram"]
        hide = omit_threshold.is_set()
        for upper in boundaries:
            counts[upper] += sum(ms <= upper for ms in observations)
            if upper == 250 and hide:
                continue
            label = "+Inf" if math.isinf(upper) else str(upper / 1000)
            lines.append(f'shipment_duration_seconds_bucket{{le="{label}"}} {counts[upper]}')
        lines.extend([f"shipment_duration_seconds_count {total}",
                      f"shipment_duration_seconds_sum {duration_ms / 1000}"])
        return ("\n".join(lines) + "\n").encode()

    return metrics


def configure(directory, west, east):
    def target(server, warehouse, instance):
        return {"targets": [f"{HOST}:{server.server_port}"],
                "labels": {"warehouse": warehouse, "instance": instance}}

    config = {
        "global": {"scrape_interval": "1s", "scrape_timeout": "800ms", "evaluation_interval": "1s"},
        "scrape_configs": [{"job_name": "shipment", "static_configs": [
            target(west, "west", "a"), target(east, "east", "b")]}],
        "rule_files": ["threshold.yml"],
    }
    (directory / "prometheus.yml").write_text(json.dumps(config), encoding="utf-8")
    rules = (LAB / "threshold.yml").read_text(encoding="utf-8")
    # Evaluate more frequently, retaining the full one-minute lookback.
    (directory / "threshold.yml").write_text(rules.replace("interval: 10s", "interval: 1s"),
                                             encoding="utf-8")


def exercise(url, hide):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"fleet:shipment_latency:.*|worker:shipment_latency:.*|up"}'
             ' or shipment_duration_seconds_bucket{le="0.25"}')
    start = time.monotonic()

    def wait(stage, exported, ready, timeout=24, hold_until=None):
        until = time.monotonic() + timeout
        matches = 0
        last = None
        while time.monotonic() < until:
            time.sleep(1)
            try:
                with opener.open(url + "query?" + urlencode({"query": query}), timeout=3) as resp:
                    samples = json.load(resp)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "different-layouts":
                    continue
                raise
            values = {}
            for sample in samples:
                metric = sample["metric"]
                key = (metric["__name__"].split(":")[-1], metric.get("instance"), metric.get("le"))
                values[key] = float(sample["value"][1])

            def get(name, instance=None, le=None):
                return values.get((name, instance, le))

            present = get("shipment_duration_seconds_bucket", "b", "0.25") is not None
            complete = get("complete1m")
            attempts = get("attempts_per_second1m")
            ratio = get("within250ms_ratio1m")
            up = [get("up", worker) for worker in ("a", "b")]
            last = (up, present, complete, attempts, ratio)
            if hold_until is not None and time.monotonic() < hold_until:
                if complete == 1 or attempts is not None or ratio is not None:
                    raise AssertionError(f"published with a known scrape gap: {last}")
            if ready:
                ok = (attempts is not None and abs(attempts - 110) < 1
                      and ratio is not None and abs(ratio - 100 / 110) < 0.002)
            else:
                ok = attempts is None and ratio is None
            ok = (ok and up == [1, 1] and present == exported and complete == int(ready)
                  and (get("scrapes1m", "b") or 0) >= 6
                  and get("within250ms_rate1m", "a") is not None
                  and get("bucket_rate1m", "b", "+Inf") is not None)
            matches = matches + 1 if ok else 0
            if matches >= 2:
                print(f"{stage} t={time.monotonic() - start:.0f}s up={up} east.250={present} "
                      f"complete={complete} attempts/s={attempts} ratio={ratio}")
                return
        raise TimeoutError(f"{stage}: last observation {last}")

    wait("different-layouts", True, True, timeout=85)
    hide.set()
    wait("bucket-lost", False, False)
    hide.clear()
    # The last missing scrape is still in the window. Check every poll,
    # allowing a margin for scrape, evaluation and query phase offsets.
    hold_until = time.monotonic() + 50
    wait("warming", True, False, hold_until=hold_until)
    wait("recovered", True, True, timeout=85, hold_until=hold_until)


def main():
    hide = threading.Event()
    west = exporter([100, 250, 500, math.inf], [100] * 99 + [500], threading.Event())
    east = exporter([200, 250, 1000, math.inf], [250] + [750] * 9, hide)
    with tempfile.TemporaryDirectory() as tmp, endpoint(west) as a, endpoint(east) as b:
        directory = Path(tmp)
        configure(directory, a, b)
        with serve(directory) as url:
            exercise(url, hide)


if __name__ == "__main__":
    main()
