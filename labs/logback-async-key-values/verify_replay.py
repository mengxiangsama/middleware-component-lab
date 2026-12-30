"""Compare the actual Logback archives and a conflicting replay in both input orders."""
import sys
from pathlib import Path

from reconcile import reconcile


def window(path):
    return [Path(path + ".window") / name
            for name in ("history.2.jsonl", "history.1.jsonl", "active.jsonl")]


if not __debug__:
    raise RuntimeError("enable assertions")

original, retry = map(window, sys.argv[1:])
pending = {"E1": ("O42", 1, "PENDING"), "E2": ("O42", 2, "PENDING")}
expected = pending | {"E3": ("O42", 3, "SHIPPED")}
assert reconcile(original + original[::-1]) == (expected, {})
assert reconcile(original + retry[:2]) == (expected, {})
print("O42 replay: 6 rows -> 3 events, PENDING=2 SHIPPED=1")
conflicts = {"E3": [("O42", 3, "PENDING"), ("O42", 3, "SHIPPED")]}
for paths in (original + retry, retry + original, original + retry + original):
    assert reconcile(paths) == (pending, conflicts)
print("O42 conflict: accepted=E1,E2 review=E3 SHIPPED=0 both orders")
try:
    reconcile(original + [Path(sys.argv[1]).with_name("events.jsonl")])
except ValueError as exc:
    assert str(exc) == "incomplete event identity"
else:
    raise AssertionError("unidentified events must stop the report")
