"""Reconcile a shared shipment roster against an independent on-duty list."""
import json
import math
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_frozen import worker
from verify_live import HOST, configure, endpoint, serve


def lines(rows):
    return ("\n".join(rows) + "\n").encode()


# Each fixture exports its own view. The assignment source still knows b
# while both file discovery and the scrape roster omit it.
def duty():
    now = int(time.time())
    rows = []
    for warehouse, ids in {"east": ["a", "b"], "west": ["a"], "quiet": ["a"]}.items():
        w = f'warehouse="{warehouse}"'
        rows.extend([
            f'shipment_duty_workers{{{w}}} {len(ids)}',
            f'shipment_duty_confirmed_timestamp_seconds{{{w}}} {now}',
        ])
        rows.extend(f'shipment_duty_worker{{{w},cluster="blue",worker_id="{i}"}} 1' for i in ids)
    return lines(rows)


def scope():
    now = int(time.time())
    rows = []
    for warehouse in ("east", "west", "quiet"):
        w = f'warehouse="{warehouse}"'
        rows.extend([
            f'shipment_scope_clusters{{{w}}} 1',
            f'shipment_scope_confirmed_timestamp_seconds{{{w}}} {now}',
            f'shipment_required_cluster{{{w},cluster="blue"}} 1',
        ])
    return lines(rows)


def roster(repaired):
    now = int(time.time())
    rows = []
    for warehouse in ("east", "west", "quiet"):
        w = f'warehouse="{warehouse}",cluster="blue"'
        ids = ["a", "b"] if warehouse == "east" and repaired else ["a"]
        rows.extend([
            f'shipment_roster_declared_workers{{{w}}} {len(ids)}',
            f'shipment_roster_confirmed_timestamp_seconds{{{w}}} {now}',
        ])
        rows.extend(f'shipment_expected_worker{{{w},instance="{i}"}} 1' for i in ids)
    return lines(rows)


def exercise(url, source, repair):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"warehouse:shipping:(rollup_success_ratio2m|duty_ready2m|duty_success_ratio2m)|'
             'warehouse_instance:shipping:(duty_unlisted2m|duty_mismatch)"}'
             ' or up{job="duty"} or up{job="shipment",warehouse="east",instance="b"}'
             ' or shipment_expected_worker{job="roster",warehouse="east",instance="b"}')
    request = url + "query?" + urlencode({"query": query})
    started = time.monotonic()

    def wait(stage, timeout=30):
        deadline = time.monotonic() + timeout
        consecutive = 0
        values = {}
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "missing":
                    continue
                raise
            values = {}
            for sample in samples:
                labels = sample["metric"]
                key = (labels.get("warehouse"), labels["__name__"].split(":")[-1],
                       labels.get("cluster"), labels.get("instance"))
                if key in values:
                    raise ValueError(f"duplicate series: {key}")
                values[key] = float(sample["value"][1])

            def row(w):
                return tuple(values.get((w, metric, None, None)) for metric in
                             ("rollup_success_ratio2m", "duty_ready2m", "duty_success_ratio2m"))

            east, west, quiet = map(row, ("east", "west", "quiet"))
            gaps = {key for key, value in values.items()
                    if key[1] in ("duty_unlisted2m", "duty_mismatch") and value == 1}
            ok = quiet == (None, 1, None) and west[1] == 1 and all(
                math.isclose(v or 0, 0.8) for v in (west[0], west[2]))
            if stage == "missing":
                ok = ok and east == (1, 0, None) and gaps == {
                    ("east", kind, "blue", "b") for kind in ("duty_unlisted2m", "duty_mismatch")}
            elif stage == "warming":
                ok = (ok and not gaps and east[0] is not None and 0.97 < east[0] < 1
                      and east[1:] == (0, None))
            elif stage == "offline":
                ok = (all(row(w)[1:] == (0, None) for w in ("east", "west", "quiet"))
                      and math.isclose(west[0] or 0, 0.8) and abs((east[0] or 0) - 0.99) < 0.002)
            else:
                ok = (ok and not gaps and east[1] == 1 and east[0] == east[2]
                      and abs((east[2] or 0) - 0.99) < 0.002)
            # Confirm the source outage and the discovery repair independently
            # of the recording rules. A failed scrape is not an absent target.
            duty_up = [v for k, v in values.items() if k[:2] == (None, "up")]
            expected = None if stage == "missing" else 1
            ok = (ok and duty_up == [0 if stage == "offline" else 1]
                  and values.get(("east", "up", "blue", "b")) == expected
                  and values.get(("east", "shipment_expected_worker", "blue", "b")) == expected)
            consecutive = consecutive + 1 if ok else 0
            if consecutive == 2:
                with opener.open(url + "rules", timeout=3) as response:
                    groups = json.load(response)["data"]["groups"]
                if not groups or any(rule["health"] != "ok" for g in groups for rule in g["rules"]):
                    raise RuntimeError(f"rule evaluation failed at {stage}")
                print(f"{stage} t={time.monotonic()-started:.1f}s east={east} west={west} quiet={quiet}")
                return
        raise TimeoutError(f"{stage}: {values}")

    wait("missing")
    repair()
    wait("warming")
    wait("recovered", timeout=150)
    source.failing.set()
    wait("offline")
    source.failing.clear()
    wait("restored")


def main():
    repaired = threading.Event()
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        directory = Path(tmp)
        inventory = stack.enter_context(endpoint(lambda: roster(repaired.is_set())))
        routing = stack.enter_context(endpoint(scope))
        source = stack.enter_context(endpoint(duty))

        def exporter(outcomes):
            return stack.enter_context(endpoint(worker(outcomes, threading.Event())))

        east, west = exporter([True] * 98), exporter([True] * 4 + [False])
        quiet, missing = exporter([]), exporter([True, False])
        configure(directory, inventory, east, west)
        path = directory / "prometheus.yml"
        config = json.loads(path.read_text(encoding="utf-8"))
        jobs = config["scrape_configs"]
        shipment = next(job for job in jobs if job["job_name"] == "shipment")
        del shipment["static_configs"]
        shipment["file_sd_configs"] = [{"files": ["targets.json"], "refresh_interval": "1s"}]
        for name, server in [("scope", routing), ("duty", source)]:
            jobs.append({"job_name": name, "honor_timestamps": False,
                         "static_configs": [{"targets": [f"{HOST}:{server.server_port}"]}]})
        path.write_text(json.dumps(config), encoding="utf-8")

        def publish(include_b):
            members = [("east", "a", east), ("west", "a", west), ("quiet", "a", quiet)]
            if include_b:
                members.append(("east", "b", missing))
            targets = [{"targets": [f"{HOST}:{server.server_port}"],
                        "labels": {"warehouse": w, "cluster": "blue", "instance": i}}
                       for w, i, server in members]
            draft = directory / "targets.tmp"
            draft.write_text(json.dumps(targets), encoding="utf-8")
            draft.replace(directory / "targets.json")

        def repair():
            publish(True)
            repaired.set()

        publish(False)
        with serve(directory) as url:
            exercise(url, source, repair)


if __name__ == "__main__":
    main()
