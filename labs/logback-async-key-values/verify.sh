#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/logback-async-key-values.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
jars=${LAB_LOGBACK_JARS:-$temp}
if test -z "${LAB_LOGBACK_JARS:-}"; then
  base=https://repo.maven.apache.org/maven2
  logback=1.5.38
  slf4j=2.0.17
  curl --parallel --parallel-max 3 --fail-early -fLsS --connect-timeout 10 --max-time 20 \
    -o "$temp/logback-classic-$logback.jar" "$base/ch/qos/logback/logback-classic/$logback/logback-classic-$logback.jar" \
    -o "$temp/logback-core-$logback.jar" "$base/ch/qos/logback/logback-core/$logback/logback-core-$logback.jar" \
    -o "$temp/slf4j-api-$slf4j.jar" "$base/org/slf4j/slf4j-api/$slf4j/slf4j-api-$slf4j.jar"
fi
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$jars"; sha256sum -c "$here/SHA256SUMS")
else
  (cd "$jars"; shasum -a 256 -c "$here/SHA256SUMS")
fi
java -cp "$jars/*" "$here/Verify.java" "$temp/events.jsonl"
python3 -B - "$temp/events.jsonl" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    events = [json.loads(line) for line in stream]

checks = [
    ("unsafe", "SHIPPED", "SHIPPED"),
    ("field-only", "SHIPPED", "PENDING"),
    ("safe", "PENDING", "PENDING"),
]
if len(events) != len(checks):
    raise SystemExit("incomplete or duplicated file")
for row, (name, argument, status) in zip(events, checks):
    expected = {"message": name + " {}", "formattedMessage": name + " PENDING",
                "arguments": [argument], "kvpList": [{"status": status}], "mdc": {"order": "O42"}}
    if any(row.get(key) != value for key, value in expected.items()):
        raise SystemExit("unexpected JSON fields for " + name)
    print(f"JSON {name}: formatted=PENDING argument={argument} status={status} order=O42")

from pathlib import Path

window = Path(sys.argv[1] + ".window")
names = ["history.2.jsonl", "history.1.jsonl", "active.jsonl"]
if sorted(p.name for p in window.iterdir()) != sorted(names):
    raise SystemExit("unexpected archive set")
for name, original in zip(names, events):
    rows = (window / name).read_text(encoding="utf-8").splitlines()
    if len(rows) != 1 or json.loads(rows[0]) != original:
        raise SystemExit("missing, repeated or changed event in " + name)
print("O42 active=1 archived=2 total=3 order=unsafe,field-only,safe")
PY

for mode in replay conflict; do
  java -cp "$jars/*" "$here/Verify.java" "$temp/$mode.jsonl" "$mode"
done
python3 -B "$here/verify_replay.py" "$temp/replay.jsonl" "$temp/conflict.jsonl"

if [ "${LAB_LOG_HISTORY:-0}" = 1 ]; then
  for phase in initial retry rollback conflict; do
    python3 -B "$here/verify_history.py" "$temp" "$phase"
  done
fi
