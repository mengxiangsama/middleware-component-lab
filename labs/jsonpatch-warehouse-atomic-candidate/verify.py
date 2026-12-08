#!/usr/bin/env python3
from copy import deepcopy
from importlib.metadata import version

from jsonpatch import JsonPatch, JsonPatchException
from jsonpointer import JsonPointerException

BEFORE = {"revision": 7, "routes": {"north/returns": {"quota": 4}, "south": {"quota": 5}}}
FIELD = "/routes/north~1returns/quota"

def rejects(operations, draft, *, in_place=False):
    try:
        JsonPatch(operations).apply(draft, in_place=in_place)
    except (JsonPatchException, JsonPointerException) as error:
        return type(error).__name__
    raise AssertionError("expected the patch to be rejected")

def publish(snapshot, operations):
    candidate = JsonPatch(operations).apply(snapshot, in_place=False)
    quotas = candidate["routes"]
    assert all(type(row["quota"]) is int and 1 <= row["quota"] <= 50 for row in quotas.values())
    assert candidate["revision"] == snapshot["revision"] + 1
    return candidate

first_write = {"op": "replace", "path": FIELD, "value": 9}
late_check = [first_write, {"op": "test", "path": "/revision", "value": 6}]
bad_live = deepcopy(BEFORE)
assert rejects(late_check, bad_live, in_place=True) == "JsonPatchTestFailed"
assert bad_live["routes"]["north/returns"]["quota"] == 9 and bad_live["revision"] == 7

live = deepcopy(BEFORE)
assert rejects(late_check, live) == "JsonPatchTestFailed"
assert live == BEFORE
invalid_next = [first_write, {"op": "replace", "path": "/routes/unknown/quota", "value": 3}]
assert rejects(invalid_next, live) == "JsonPointerException"
assert live == BEFORE

ok = [{"op": "test", "path": "/revision", "value": 7}, first_write,
      {"op": "replace", "path": "/revision", "value": 8}]
after = publish(live, ok)
assert live == BEFORE
assert after == {"revision": 8, "routes": {"north/returns": {"quota": 9}, "south": {"quota": 5}}}
assert rejects(ok, after) == "JsonPatchTestFailed"
assert after["routes"]["north/returns"]["quota"] == 9

print(f"jsonpatch={version('jsonpatch')} in_place_failure=quota9/rev7 "
      "copy_failures=quota4/rev7 valid_copy=quota9/rev8 south=5 replay_rejected=true")
