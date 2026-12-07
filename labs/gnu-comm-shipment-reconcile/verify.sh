#!/bin/sh
set -eu
export LC_ALL=C
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-comm.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$tmp"

printf '%s\n' 42 000070 000042 > expected.raw
printf '%s\n' 9000 42 000042 000042 > scanned.raw

# Two files in the same wrong order can look fine until order is enforced.
printf '%s\n' 42 000042 > descending
comm -3 descending descending > unchecked
test ! -s unchecked
if comm --check-order -3 descending descending > invalid.out 2> invalid.err; then
    echo "order check did not fail" >&2
    exit 1
fi
grep -q 'not in sorted order' invalid.err

sort expected.raw > expected.sorted
sort scanned.raw > scanned.sorted
# Raw multiset difference wrongly mixes duplicate events with unexpected IDs.
comm --check-order -13 expected.sorted scanned.sorted > raw-actual-only
printf '%s\n' 000042 9000 > wanted
cmp -s raw-actual-only wanted

# Compare membership separately from event multiplicity.
uniq -d scanned.sorted > duplicate-scans
uniq expected.sorted > expected.set
uniq scanned.sorted > scanned.set
comm --check-order -23 expected.set scanned.set > missing
comm --check-order -13 expected.set scanned.set > unexpected
comm --check-order -12 expected.set scanned.set > matched
printf '%s\n' 000042 > wanted; cmp -s duplicate-scans wanted
printf '%s\n' 000070 > wanted; cmp -s missing wanted
printf '%s\n' 9000 > wanted; cmp -s unexpected wanted
printf '%s\n' 000042 42 > wanted; cmp -s matched wanted
printf 'unchecked_order=EMPTY explicit_order=REJECTED\n'
for f in raw-actual-only duplicate-scans missing unexpected matched; do
    printf '%s=' "$f"
    paste -sd , "$f"
done
