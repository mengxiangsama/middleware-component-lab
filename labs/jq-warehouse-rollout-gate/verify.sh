#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
jq_bin=${JQ_BIN:-jq}
gate() {
  "$jq_bin" -e -s --arg revision r24 --argjson expected '["east-1","west-1"]' -f "$base/gate.jq"
}
expect_false() {
  label=$1 input=$2
  if output=$(printf '%s' "$input" | gate); then
    echo "$label unexpectedly passed" >&2
    exit 1
  fi
  test "$output" = false
  printf 'blocked: %s\n' "$label"
}

pass='{"revision":"r24","items":[{"id":"west-1","ready":true,"revision":"r24"},{"id":"east-1","ready":true,"revision":"r24"}]}'
test "$(printf '%s' "$pass" | gate)" = true
echo 'allowed: both expected workers ready under r24'
empty='{"revision":"r24","items":[]}'
test "$(printf '%s' "$empty" | "$jq_bin" -e 'all(.items[]; .ready == true)')" = true
echo 'control: naive all() accepts empty inventory'
expect_false 'empty inventory' "$empty"
expect_false 'missing warehouse worker' '{"revision":"r24","items":[{"id":"east-1","ready":true,"revision":"r24"}]}'
expect_false 'old worker revision' '{"revision":"r24","items":[{"id":"east-1","ready":true,"revision":"r24"},{"id":"west-1","ready":true,"revision":"r23"}]}'
expect_false 'duplicate worker identity' '{"revision":"r24","items":[{"id":"east-1","ready":true,"revision":"r24"},{"id":"east-1","ready":true,"revision":"r24"}]}'
expect_false 'string instead of ready boolean' '{"revision":"r24","items":[{"id":"east-1","ready":"true","revision":"r24"},{"id":"west-1","ready":true,"revision":"r24"}]}'
expect_false 'no payload' ''
expect_false 'multiple snapshots' "$empty $pass"
if printf '%s' '{"malformed":' | gate >/dev/null 2>&1; then
  echo 'malformed JSON unexpectedly passed' >&2
  exit 1
fi
echo 'blocked: malformed JSON'
