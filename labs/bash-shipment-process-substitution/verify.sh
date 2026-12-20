#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf 'waybill,units\n000042,2\n000043,3\n' >"$work/expected.csv"
printf 'waybill,units\n000040,1\n' >"$work/old.csv"
cp -- "$work/old.csv" "$work/current.csv"

# Even with pipefail, process substitution is not a pipeline component.
cmp -s -- "$work/expected.csv" <(bash "$here/producer-fixture.sh" failed-after-output)
printf 'process substitution: comparison exit=0 with producer exit=17\n'

rc=0
bash "$here/publish.sh" "$work/current.csv" "$work/expected.csv"     bash "$here/producer-fixture.sh" failed-after-output || rc=$?
[[ $rc == 17 ]]
cmp -s -- "$work/current.csv" "$work/old.csv"

rc=0
bash "$here/publish.sh" "$work/current.csv" "$work/expected.csv"     bash "$here/producer-fixture.sh" wrong-membership || rc=$?
[[ $rc == 1 ]]
cmp -s -- "$work/current.csv" "$work/old.csv"

rc=0
bash "$here/publish.sh" "$work/current.csv" "$work/absent.csv"     bash "$here/producer-fixture.sh" sealed || rc=$?
[[ $rc == 2 ]]
cmp -s -- "$work/current.csv" "$work/old.csv"

bash "$here/publish.sh" "$work/current.csv" "$work/expected.csv"     bash "$here/producer-fixture.sh" sealed
cmp -s -- "$work/current.csv" "$work/expected.csv"
shopt -s nullglob
stages=("$work"/.shipment.*)
[[ ${#stages[@]} -eq 0 ]]
printf 'explicit gates: producer=17, mismatch=1, read error=2 kept old; success installed 2 waybills\n'
