"""Run the actual etcd gateway and compare dispatchable station lists."""
from base64 import b64decode, b64encode
import json
from pathlib import Path
import sys
import time
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "etcd-packing-route-mod-revision"))
from verify import main


def encode(data):
    return b64encode(data.encode()).decode()


def exercise(endpoint, member, *, handover=False):
    http = build_opener(ProxyHandler({}))

    def post(path, data):
        req = Request(endpoint + "/v3/" + path, json.dumps(data).encode(),
                      {"Content-Type": "application/json"})
        with http.open(req, timeout=2) as response:
            return json.load(response)

    deadline = time.monotonic() + 10
    while True:
        try:
            members = post("cluster/member/list", {})["members"]
            assert [item["name"] for item in members] == [member], members
            break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)

    def grant(ttl=60):
        return post("lease/grant", {"TTL": str(ttl)})["ID"]

    def revoke(lease):
        post("lease/revoke", {"ID": lease})

    def put(key, value, lease=None):
        request = {"key": encode(key), "value": encode(value)}
        if lease is not None:
            request["lease"] = lease
        return request

    def record(key):
        rows = post("kv/range", {"key": encode(key)}).get("kvs", [])
        assert len(rows) <= 1, rows
        return rows[0] if rows else None

    def change(key, recorded, operation, *, owner_lease=None):
        comparison = (
            {"target": "MOD", "mod_revision": recorded["mod_revision"]}
            if recorded else {"target": "VERSION", "version": "0"}
        )
        conditions = [{"key": encode(key), "result": "EQUAL", **comparison}]
        if owner_lease is not None:
            conditions.append({"key": encode(key), "result": "EQUAL",
                               "target": "LEASE", "lease": owner_lease})
        result = post("kv/txn", {
            "compare": conditions,
            "success": [operation],
        })
        return result.get("succeeded", False)

    def dispatch(key):
        row = record(key)
        return b64decode(row["value"]).decode() if row else None

    if handover:
        from verify_handover import verify
        return verify(grant, revoke, put, record, change)

    config = "/packing/config/station-7"
    broken = "/packing/control/station-7"
    live = "/packing/live/station-7"
    post("kv/put", put(config, "station-7:quota=12"))

    lease = grant()
    post("kv/put", put(broken, "A:ready", lease))
    post("kv/put", put(broken, "A:ready:2"))  # Omitting lease detaches it.
    assert not int(record(broken).get("lease", "0"))
    revoke(lease)
    assert dispatch(broken) == "A:ready:2"
    print("control: plain PUT detached lease; retired A is still in discovery")

    a, b, loser = grant(), grant(), grant()
    assert change(live, None, {"request_put": put(live, "A:ready", a)})
    assert not change(live, None, {"request_put": put(live, "C:ready", loser)})
    before_edit = record(live)
    assert before_edit["lease"] == a and dispatch(live) == "A:ready"
    assert change(live, before_edit, {"request_put": put(live, "A:ready:2", a)}, owner_lease=a)
    assert record(live)["lease"] == a

    before_handover = record(live)
    assert change(live, before_handover, {"request_put": put(live, "B:ready", b)}, owner_lease=a)
    assert not change(live, before_handover, {"request_put": put(live, "C:ready", loser)})
    assert not change(live, before_handover, {"request_put": put(live, "A:ready", a)})
    assert not change(live, before_handover, {"request_delete_range": {"key": encode(live)}})
    b_record = record(live)
    assert b_record["lease"] == b
    # Re-reading the new modification revision does not transfer ownership.
    assert not change(live, b_record, {"request_put": put(live, "A:ready", a)}, owner_lease=a)
    assert not change(live, b_record, {"request_delete_range": {"key": encode(live)}},
                      owner_lease=a)
    revoke(loser)
    revoke(a)
    assert dispatch(live) == "B:ready" and record(live)["lease"] == b
    print("handover: stale edit/delete refused; revoking A and C leaves B discoverable")
    revoke(b)
    assert dispatch(live) is None and dispatch(config) == "station-7:quota=12"

    expiry = grant(2)
    assert change(live, None, {"request_put": put(live, "D:ready", expiry)})
    assert dispatch(live) == "D:ready" and record(live)["lease"] == expiry
    deadline = time.monotonic() + 12
    while dispatch(live) is not None:
        if time.monotonic() >= deadline:
            raise AssertionError("station D still discoverable after lease expiry")
        time.sleep(0.1)
    assert dispatch(config) == "station-7:quota=12"
    print("revoke B and natural expiry D both remove live registration; quota stays 12")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to execute verification assertions.")
    if sys.argv[1:] not in ([], ["--handover"]):
        raise SystemExit("Usage: verify.py [--handover]")
    main(lambda endpoint, member: exercise(endpoint, member, handover=bool(sys.argv[1:])))
