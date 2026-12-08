#!/usr/bin/env python3
from importlib.metadata import version

from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

ARTIFACTS = [
    "1.4.1", "1.4.2", "1.4.9", "1.4.10", "1.4.11rc1", "1.4.10+warehouse.patch", "1.5.0", "unknown",
]
PATCH = SpecifierSet("~=1.4.2")

def choose(names):
    accepted, invalid = [], []
    for candidate in names:
        try:
            parsed = Version(candidate)
        except InvalidVersion:
            invalid.append(candidate)
            continue
        if parsed.local is None and PATCH.contains(parsed, prereleases=False):
            accepted.append(parsed)
    return (max(accepted) if accepted else None), invalid

assert PATCH.contains("1.4.10", prereleases=False)
assert PATCH.contains("1.4.10+warehouse.patch", prereleases=False)  # range alone doesn't exclude local
assert not PATCH.contains("1.4.11rc1", prereleases=False)
assert PATCH.contains("1.4.11rc1", prereleases=True)
assert not PATCH.contains("1.5.0", prereleases=False)
assert SpecifierSet("~=1.4").contains("1.5.0", prereleases=False)
assert max(["1.4.9", "1.4.10"]) == "1.4.9"

selected, rejected = choose(ARTIFACTS)
assert selected == Version("1.4.10") and rejected == ["unknown"]
active = Version("1.4.9")
next_choice, _ = choose(["1.4.11rc1", "1.4.10+warehouse.patch", "1.5.0"])
if next_choice is not None:
    active = next_choice
assert next_choice is None and active == Version("1.4.9")
print(f"packaging={version('packaging')} lexical=1.4.9 selected={selected} "
      f"invalid={rejected} broad_allows_1.5.0=true no_eligible_kept={active}")
