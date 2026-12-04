#!/bin/sh
set -eu
if [ "$#" -ne 1 ]; then
  echo "usage: verify.sh /path/to/xxHash-v0.8.3" >&2
  exit 2
fi
lib=$(CDPATH= cd -- "$1" && pwd)
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT
"${CC:-cc}" -std=c11 -O2 -Wall -Wextra -Werror -I"$lib" \
  "$base/fingerprint.c" "$lib/xxhash.c" -o "$work/fingerprint"
printf 'shipment,freight_cents\nS-101,120\nS-102,80\n' > "$work/report.csv"
printf 'shipment,freight_cents\nS-101,120\nS-102,81\n' > "$work/changed.csv"
one=$("$work/fingerprint" 1 < "$work/report.csv")
test "$one" = "$("$work/fingerprint" 17 < "$work/report.csv")"
test "$one" = "$("$work/fingerprint" 4096 < "$work/report.csv")"
test "$one" != "$("$work/fingerprint" 17 < "$work/changed.csv")"
test "${#one}" -eq 32
test "$one" = 1fbd95127d7326c324eae571c5c9ee57
if "$work/fingerprint" 0 < "$work/report.csv" >/dev/null 2>&1; then exit 1; fi
printf 'same byte stream with 1/17/4096-byte reads: %s\n' "$one"
echo 'changed freight changes fingerprint; invalid chunk size rejected'
