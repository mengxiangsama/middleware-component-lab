"""Real file discovery and two independent HTTP roster inputs."""
import json
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from verify_coverage import A, B, HOST, endpoint, prometheus, publish
from verify_snapshot import snapshot

C = "orders-c"

# Extend the orders job before adding the two independent roster jobs.
TARGET_RELABEL = """
    relabel_configs:
      - source_labels: [__address__]
        target_label: scrape_target"""


def frame(n, *members):
    return snapshot(int(time.time()), len(members), *members) + f"orders_roster_revision {n}\n".encode()


def run(directory, url, live, approved, approval_endpoint, endpoints):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def number(query):
        return [int(float(r["value"][1])) for r in get("query?" + urlencode({"query": query}))["result"]]

    def wait(valid, differences, alert=None, instance=None, same=None):
        deadline = time.monotonic() + 20
        consecutive = 0
        latest = None
        target = (valid, differences, [(alert, instance)] if alert else [])
        while time.monotonic() < deadline:
            try:
                alarms = get("alerts")["alerts"]
                latest = (next(iter(number("orders:roster_authority_valid")), None),
                          next(iter(number("orders:roster_members_mismatch:count")), None),
                          [(x["labels"]["alertname"], x["labels"].get("instance")) for x in alarms])
            except HTTPError as exc:
                if exc.code != 503:
                    raise
            if latest == target and (same is None or alarms[0]["activeAt"] == same):
                consecutive += 1
                if consecutive >= 4:
                    return alarms[0]["activeAt"] if alarms else None
            else:
                consecutive = 0
            time.sleep(.4)
        raise TimeoutError((target, latest, same))

    unknown, missing = "OrdersRosterAuthorityUnknown", "OrdersApprovedTargetUnconfirmed"
    first = wait(0, 2, unknown)
    live[0] = frame(7, A, B)  # Correct IDs, still the earlier revision.
    wait(0, 0, unknown, same=first)
    live[0] = frame(8, A, B)
    wait(1, 0, missing, B)
    publish(directory, endpoints)
    wait(1, 0)
    # Explicit dual empty is valid; failure of one source is not.
    approved[0] = live[0] = frame(9)
    wait(1, 0)
    approval_endpoint.failing.set()
    wait(0, 0, unknown)
    approval_endpoint.failing.clear()
    wait(1, 0)
    print("PASS Prometheus: same-count wrong member and old revision blocked; corrected B alone missing, restored after discovery")
    print("PASS explicit dual empty valid, approval scrape failure unknown, recovery accepted")


def main():
    live, approved = [frame(8, A, C)], [frame(8, A, B)]
    with (tempfile.TemporaryDirectory(prefix="orders-authority-") as tmp, endpoint() as a, endpoint() as b,
          endpoint(lambda: live[0]) as roster, endpoint(lambda: approved[0]) as authority):
        directory = Path(tmp)
        publish(directory, {A: a})
        config = f"""{TARGET_RELABEL}
  - job_name: orders-roster
    static_configs:
      - targets: ["{HOST}:{roster.server_port}"]
  - job_name: orders-authority
    static_configs:
      - targets: ["{HOST}:{authority.server_port}"]
"""
        with prometheus(directory, "roster-authority.yml", config) as url:
            run(directory, url, live, approved, authority, {A: a, B: b})


if __name__ == "__main__":
    main()
