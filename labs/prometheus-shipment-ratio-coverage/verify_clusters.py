"""Exercise equal worker names under a shared roster and a two-minute identity guard."""
import json
import math
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_frozen import worker
from verify_live import HOST, configure, endpoint, serve


class Roster:
    mode = "blue-only"

    def metrics(self):
        mode = self.mode
        now = int(time.time())
        groups = [("blue", "east"), ("blue", "west")]
        if mode != "blue-only":
            groups.append(("green", "east"))
        rows = []
        for cluster, warehouse in groups:
            labels = f'cluster="{cluster}",warehouse="{warehouse}"'
            expired = mode == "expired" and (cluster, warehouse) == ("blue", "east")
            rows.extend([
                f'shipment_expected_worker{{{labels},instance="a"}} 1',
                f'shipment_roster_declared_workers{{{labels}}} 1',
                f'shipment_roster_confirmed_timestamp_seconds{{{labels}}} {now - 180 if expired else now}',
            ])
        return ("\n".join(rows) + "\n").encode()


def publish(directory, blue=None, unknown=None):
    targets = []
    for server, labels in [(blue, {"cluster": "blue"}), (unknown, {})]:
        if server is not None:
            targets.append({"targets": [f"{HOST}:{server.server_port}"],
                            "labels": {"warehouse": "east", "instance": "a", **labels}})
    draft = directory / "workers.tmp"
    draft.write_text(json.dumps(targets), encoding="utf-8")
    draft.replace(directory / "workers.json")


def exercise(url, roster, directory, blue, unknown):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"cluster_warehouse:shipping:success_ratio2m|'
             'warehouse:shipping:(audited_success_ratio2m|missing_cluster2m|coverage)|'
             'warehouse_instance:shipping:unlisted2m|up",warehouse=~"east|west"}')
    request = url + "query?" + urlencode({"query": query})
    start = time.monotonic()

    def wait(stage, expected, *, ambiguous=False, present=False, timeout=35):
        deadline = time.monotonic() + timeout
        consecutive = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "mismatch":
                    continue
                raise
            values = {}
            for sample in samples:
                m = sample["metric"]
                key = (m["warehouse"], m.get("cluster"), m["__name__"].split(":")[-1])
                if key in values:
                    raise ValueError(f"duplicate series: {key}")
                values[key] = float(sample["value"][1])

            def east(cluster, metric="success_ratio2m"):
                return values.get(("east", cluster, metric))

            pair = east("blue"), east("green")
            west = values.get(("west", "blue", "success_ratio2m"))
            audit = east("blue", "audited_success_ratio2m"), east("green", "audited_success_ratio2m")
            missing = east(None, "missing_cluster2m")
            active = east(None, "up")
            last = (pair, west, audit, missing, active)
            ok = (pair == expected and west is not None and math.isclose(west, 0.8)
                  and missing == (1 if ambiguous else None) and active == (1 if present else None)
                  and audit == ((0, 1) if ambiguous else expected)
                  and east("green", "up") == 1 and east(None) is None)
            if stage == "mismatch":
                ok = (ok and east("blue", "coverage") == 0 and east("blue", "up") is None
                      and east("green", "unlisted2m") == 1)
            else:
                ok = ok and east("blue", "coverage") == east("green", "coverage") == 1
            consecutive = consecutive + 1 if ok else 0
            if consecutive >= 2:
                print(f"{stage} t={time.monotonic() - start:.0f}s blue={pair[0]} green={pair[1]} "
                      f"west={west:.2f} unknown_up={active} missing={missing} audit={audit}")
                return
        raise TimeoutError(f"{stage}: {last}")

    wait("mismatch", (None, None))
    publish(directory, blue)
    roster.mode = "both"
    wait("separate", (0, 1))
    roster.mode = "expired"
    wait("expired", (None, 1))
    roster.mode = "both"
    wait("restored", (0, 1))
    publish(directory, blue, unknown)
    wait("ambiguous", (None, None), ambiguous=True, present=True)
    publish(directory, blue)
    wait("retired", (None, None), ambiguous=True)
    wait("clear", (0, 1), timeout=155)


def main():
    roster = Roster()
    with (tempfile.TemporaryDirectory() as tmp, endpoint(roster.metrics) as source,
          endpoint(worker([False], threading.Event())) as blue,
          endpoint(worker([True], threading.Event())) as green,
          endpoint(worker([True] * 4 + [False], threading.Event())) as west,
          endpoint(worker([False], threading.Event())) as unknown):
        directory = Path(tmp)
        configure(directory, source, green, west)
        publish(directory)
        path = directory / "prometheus.yml"
        config = json.loads(path.read_text(encoding="utf-8"))
        job = next(j for j in config["scrape_configs"] if j["job_name"] == "shipment")
        for item in job["static_configs"]:
            labels = item["labels"]
            labels.update(cluster="green" if labels["warehouse"] == "east" else "blue", instance="a")
        job["file_sd_configs"] = [{"files": ["workers.json"], "refresh_interval": "1s"}]
        path.write_text(json.dumps(config), encoding="utf-8")
        with serve(directory) as url:
            exercise(url, roster, directory, blue, unknown)


if __name__ == "__main__":
    main()
