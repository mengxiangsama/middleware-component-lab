#!/bin/sh
set -eu
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat > "$tmp/expected.json" <<'JSON'
[
  {"warehouse":"east","waybill":"9223372036854775806","pieces":2},
  {"warehouse":"west","waybill":"9223372036854775807","pieces":4},
  {"warehouse":"east","waybill":"000042","pieces":1}
]
JSON
jq 'reverse' "$tmp/expected.json" > "$tmp/valid.json"
gate() {
  jq -ces --slurpfile expected "$tmp/expected.json" -f "$here/gate.jq" "$1"
}
reject() {
  if gate "$1" > "$tmp/out" 2> "$tmp/error"; then
    echo "unexpected approval: $1" >&2
    exit 1
  fi
  test ! -s "$tmp/out"
}
test "$(gate "$tmp/valid.json")" = '{"waybills":3,"pieces":7}'

# Legacy numeric fields: untouched representation can look exact. +0 forces
# arithmetic, making adjacent IDs collide; total pieces does not change.
printf '%s\n' '[9223372036854775806,9223372036854775807]' > "$tmp/numeric.json"
jq -e 'unique | length == 2' "$tmp/numeric.json" >/dev/null
jq -e 'map(. + 0) | unique | length == 1' "$tmp/numeric.json" >/dev/null
jq 'map(.waybill |= tonumber)' "$tmp/expected.json" > "$tmp/bad.json"
jq -e '[.[].pieces] | add == 7' "$tmp/bad.json" >/dev/null
reject "$tmp/bad.json"

for change in \
  '.[2].waybill="42"' \
  '.[0].waybill=.[1].waybill' \
  '.[0].waybill="9223372036854775805"' \
  '.[0].pieces=4 | .[1].pieces=2' \
  '.[0].warehouse="west"' \
  '.[0].waybill += "\n"' \
  '.[0].pieces=1.5' \
  '[]'; do
  jq "$change" "$tmp/expected.json" > "$tmp/bad.json"
  reject "$tmp/bad.json"
done
cat "$tmp/valid.json" "$tmp/valid.json" > "$tmp/bad.json"
reject "$tmp/bad.json"
printf '%s\n' '[' > "$tmp/bad.json"
reject "$tmp/bad.json"
cp "$tmp/expected.json" "$tmp/original.json"
jq '.[0].waybill=.[1].waybill' "$tmp/original.json" > "$tmp/expected.json"
reject "$tmp/valid.json"
printf '%s\n' 'PASS: 3 waybills, 7 pieces; numeric collision and 12 invalid input checks blocked'
