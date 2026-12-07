#!/usr/bin/env bash
set -euo pipefail

if [[ ${1-} == --row ]]; then
  stage=$2 file=$3
  IFS=, read -r tracking units < "$file" || exit 7
  [[ $tracking =~ ^[0-9]{6}$ && $units =~ ^[1-9][0-9]*$ ]] || exit 7
  # Write only to this attempt's staging area. No external side effects.
  printf '%s,%s\n' "$tracking" "$units" >> "$stage"
  exit
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/shipment-findutils.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
script="$(cd -- "$(dirname -- "$0")" && pwd)/$(basename -- "$0")"
mkdir "$tmp/in" "$tmp/empty"
printf '000021,2\n' > "$tmp/in/west dock.scan"
printf '000022,5\n' > "$tmp/in/"$'east\nshift.scan'
printf '000023,0\n' > "$tmp/in/invalid.scan"
printf '000011,1\n' > "$tmp/live.csv"

# Both commands use a fixture that is deliberately absent.
without_pipefail=0
( set +o pipefail
  find "$tmp/missing" -type f -print0 2>/dev/null |
    xargs -0 -r -n 1 bash "$script" --row "$tmp/none.csv"
) || without_pipefail=$?
[[ $without_pipefail == 0 && ! -e $tmp/none.csv ]]
with_pipefail=0
( find "$tmp/missing" -type f -print0 2>/dev/null |
    xargs -0 -r -n 1 bash "$script" --row "$tmp/none.csv"
) || with_pipefail=$?
[[ $with_pipefail == 1 ]]

collect() {
  local input=$1 stage="$tmp/new.csv"
  : > "$stage"
  # Failure in either end fails this pipeline. Retain no partial publication.
  find "$input" -type f -name '*.scan' -print0 |
    xargs -0 -r -n 1 bash "$script" --row "$stage" || return $?
  [[ -s $stage ]] || return 8
  LC_ALL=C sort -o "$stage" "$stage" || return $?
  mv -- "$stage" "$tmp/live.csv" || return $?
}

rc=0
collect "$tmp/in" || rc=$?
[[ $rc == 123 ]]
[[ $(wc -l < "$tmp/new.csv") == 2 && $(cat -- "$tmp/live.csv") == '000011,1' ]]
printf 'invalid child: xargs=%s, two rows staged but old batch retained; find error without/with pipefail=%s/%s\n' \
  "$rc" "$without_pipefail" "$with_pipefail"

rc=0
collect "$tmp/empty" || rc=$?
[[ $rc == 8 && $(cat -- "$tmp/live.csv") == '000011,1' ]]
rm -- "$tmp/in/invalid.scan"
collect "$tmp/in"
[[ $(cat -- "$tmp/live.csv") == $'000021,2\n000022,5' ]]
printf 'corrected batch: one space filename + one newline filename; rows=2 units=7\n'
