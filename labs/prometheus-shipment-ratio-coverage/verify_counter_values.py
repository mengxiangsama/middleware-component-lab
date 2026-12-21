"""An ordinary NaN within a successful scrape must quarantine the affected ratio."""
import json
import math
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_frozen import worker
from verify_rollup import WORKERS, topology


def one_bad_sample(inject):
    successes, failures = WORKERS["east"]["blue"]
    if failures:
        raise ValueError("control worker must have zero errors")
    normal = worker([True] * successes, threading.Event())

    def metrics():
        payload = normal()
        if inject.is_set():
            inject.clear()
            # Corrupt only the exported field, after computing the completion gap.
            field = b'shipment_requests_total{result="error"} 0\n'
            if payload.count(field) != 1:
                raise ValueError("unexpected error counter")
            return payload.replace(field, b'shipment_requests_total{result="error"} NaN\n')
        return payload

    return metrics


def exercise(url, inject):
    opener = build_opener(ProxyHandler({}))
    target = 'job="shipment",warehouse="east",cluster="blue"'
    errors = 'shipment_requests_total{' + target + ',result="error"}'
    # Keep a distinct label so the diagnostic sum cannot collide with the latest sample.
    query = ('{__name__=~"warehouse:shipping:(coverage|raw_success_ratio2m|rollup_ready2m|'
             'rollup_success_ratio2m)|cluster_warehouse:shipping:success_ratio2m",warehouse=~"east|west"}'
             ' or warehouse_instance:shipping:scrapes2m{warehouse="east",cluster="blue",instance="a"}'
             ' or up{' + target + '} or ' + errors +
             ' or label_replace(sum_over_time(' + errors + '[2m]),"probe","error_sum","job",".+")')
    request = url + "query?" + urlencode({"query": query})

    def read():
        with opener.open(request, timeout=3) as response:
            data = json.load(response)
        values = {}
        for row in data["data"]["result"]:
            m = row["metric"]
            name = m["probe"] if "probe" in m else m["__name__"].split(":")[-1]
            key = (m["warehouse"], m.get("cluster"), name)
            if key in values:
                raise AssertionError(f"duplicate {key}")
            values[key] = float(row["value"][1])
        return values

    def wait(stage, timeout=35):
        start = time.monotonic()
        last = None
        streak = 0
        while time.monotonic() - start < timeout:
            time.sleep(1)
            try:
                values = read()
            except HTTPError as exc:
                if exc.code == 503 and stage == "initial":
                    continue
                raise

            def blue(name):
                return values.get(("east", "blue", name))

            up, current, total = blue("up"), blue("shipment_requests_total"), blue("error_sum")
            raw, coverage, shown = blue("raw_success_ratio2m"), blue("coverage"), blue("success_ratio2m")
            ready = values.get(("east", None, "rollup_ready2m"))
            east = values.get(("east", None, "rollup_success_ratio2m"))
            green = values.get(("east", "green", "success_ratio2m"))
            west = values.get(("west", None, "rollup_success_ratio2m"))
            scrapes = blue("scrapes2m")
            last = (up, current, total, raw, coverage, shown, ready, east, green, west, scrapes)
            # Require a valid latest sample and a healthy second cluster in every stage.
            ok = (up == 1 and (scrapes or 0) >= 2 and current == 0 and raw == 1 and green == 0.5
                  and math.isclose(west or 0, 0.8))
            if stage == "inside":
                ok = (ok and total is not None and math.isnan(total)
                      and coverage == 0 and shown is None and ready == 0 and east is None)
            else:
                ok = (ok and total == 0 and coverage == 1 and shown == 1 and ready == 1
                      and abs((east or 0) - 0.99) < 0.002)
            streak = streak + 1 if ok else 0
            if streak == 2:
                print(f"{stage} up={up} latest={current} sum={total} raw={raw} coverage={coverage} "
                      f"blue={shown} ready={ready} east={east} green={green} west={west} scrapes={scrapes}")
                return
        raise TimeoutError(f"{stage}: {last}")

    wait("initial")
    inject.set()
    wait("inside")
    wait("recovered", timeout=155)


if __name__ == "__main__":
    inject = threading.Event()
    with topology({("east", "blue"): one_bad_sample(inject)}) as (url, _, _):
        exercise(url, inject)
