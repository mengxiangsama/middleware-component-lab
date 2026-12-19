"""Watch a missing, restored, then retired shipping worker over a real 2m window."""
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
    def __init__(self):
        self.mode = "complete"

    def metrics(self):
        mode = self.mode
        confirmed = int(time.time())
        east_time = confirmed - 180 if mode == "expired" else confirmed
        include = mode != "one"
        declared = 3 if mode == "truncated" else 1 + int(include)
        rows = [
            'shipment_expected_worker{warehouse="east",instance="a"} 1',
            'shipment_expected_worker{warehouse="west",instance="b"} 1',
            f'shipment_roster_confirmed_timestamp_seconds{{warehouse="east"}} {east_time}',
            f'shipment_roster_confirmed_timestamp_seconds{{warehouse="west"}} {confirmed}',
            f'shipment_roster_declared_workers{{warehouse="east"}} {declared}',
            'shipment_roster_declared_workers{warehouse="west"} 1',
        ]
        if include:
            rows.append('shipment_expected_worker{warehouse="east",instance="retry"} 1')
        return ("\n".join(rows) + "\n").encode()


def publish(directory, retry):
    targets = [] if retry is None else [{
        "targets": [f"{HOST}:{retry.server_port}"],
        "labels": {"warehouse": "east", "instance": "retry"},
    }]
    path = directory / "workers.tmp"
    path.write_text(json.dumps(targets), encoding="utf-8")
    path.replace(directory / "workers.json")


def exercise(url, roster, directory):
    opener = build_opener(ProxyHandler({}))
    query = ('{__name__=~"warehouse:shipping:.*|warehouse_instance:shipping:unlisted2m|'
             'up|shipment_requests_total|shipment_roster_.*",warehouse=~"east|west"} '
             'or up{job="roster"}')
    request = url + "query?" + urlencode({"query": query})
    start = time.monotonic()

    def wait(stage, *, members, extra, active, shown, timeout=35):
        deadline = time.monotonic() + timeout
        consecutive = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                with opener.open(request, timeout=3) as response:
                    samples = json.load(response)["data"]["result"]
            except HTTPError as exc:
                if exc.code == 503 and stage == "complete":
                    continue
                raise
            values = {}
            for sample in samples:
                metric = sample["metric"]
                instance = "source" if metric.get("job") == "roster" else metric.get("instance")
                key = (metric.get("warehouse"), metric["__name__"].split(":")[-1],
                       instance, metric.get("result"))
                if key in values:
                    raise ValueError(f"duplicate {key}")
                values[key] = float(sample["value"][1])

            def east(name, instance=None, result=None):
                return values.get(("east", name, instance, result))

            west = values.get(("west", "audited_success_ratio2m", None, None))
            legacy = east("verified_success_ratio2m")
            checked = east("audited_success_ratio2m")
            ready = east("roster_ready2m")
            unlisted = east("unlisted2m", "retry")
            count = east("roster_members")
            failed = east("shipment_requests_total", "retry", "error")
            declared = east("shipment_roster_declared_workers", "source")
            confirmed = east("shipment_roster_confirmed_timestamp_seconds", "source")
            source_up = values.get((None, "up", "source", None))
            last = (count, unlisted, ready, legacy, checked, west, failed, declared, confirmed, source_up)
            expected = 1 if stage in ("omitted", "departed", "drained") else 2
            # Separate scrape schedules can yield slightly different rate estimates.
            ok = (
                source_up == 1 and confirmed is not None
                and ((time.time() - confirmed > 90) == (stage == "expired"))
                and declared == (3 if stage == "truncated" else expected)
                and west is not None and math.isclose(west, 0.8)
                and east("up", "a") == 1 and east("balanced_coverage2m") == 1
                and east("expected") == expected
                and count == members and unlisted == (1 if extra else None)
                and ready == int(shown)
                and (east("up", "retry") == 1 and failed is not None and failed > 0
                     if active else east("up", "retry") is None and failed is None)
                and legacy is not None
                and (legacy == 1 if expected == 1 else 0.85 < legacy < 0.95)
                and (checked == legacy if shown else checked is None)
            )
            consecutive = consecutive + 1 if ok else 0
            if consecutive >= 2:
                print(f"{stage} t={time.monotonic() - start:.0f}s retry={active} "
                      f"declared={declared:g} members={count} unlisted={unlisted} ready={ready:g} "
                      f"legacy={legacy:.6f} audited={checked} west={west:.3f}")
                return
        raise TimeoutError(f"{stage}: last observation {last}")

    wait("complete", members=2, extra=False, active=True, shown=True)
    roster.mode = "one"
    wait("omitted", members=1, extra=True, active=True, shown=False)
    roster.mode = "complete"
    wait("restored", members=2, extra=False, active=True, shown=True)
    for mode in ("expired", "truncated"):
        roster.mode = mode
        wait(mode, members=None, extra=False, active=True, shown=False)
        roster.mode = "complete"
        wait(mode + "-fixed", members=2, extra=False, active=True, shown=True)
    publish(directory, None)
    roster.mode = "one"
    wait("departed", members=1, extra=True, active=False, shown=False)
    wait("drained", members=1, extra=False, active=False, shown=True, timeout=155)


def main():
    roster = Roster()
    with tempfile.TemporaryDirectory() as tmp, endpoint(roster.metrics) as source, \
            endpoint(worker([True] * 9, threading.Event())) as east, \
            endpoint(worker([False], threading.Event())) as retry, \
            endpoint(worker([True] * 4 + [False], threading.Event())) as west:
        directory = Path(tmp)
        configure(directory, source, east, west)
        publish(directory, retry)
        path = directory / "prometheus.yml"
        config = json.loads(path.read_text(encoding="utf-8"))
        job = next(j for j in config["scrape_configs"] if j["job_name"] == "shipment")
        job["file_sd_configs"] = [{"files": ["workers.json"], "refresh_interval": "1s"}]
        path.write_text(json.dumps(config), encoding="utf-8")
        with serve(directory) as url:
            exercise(url, roster, directory)


if __name__ == "__main__":
    main()
