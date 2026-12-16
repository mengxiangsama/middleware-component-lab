#!/bin/sh
set -eu
test "$#" -eq 0
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
harness=$here/../clickhouse-visit-pv-uv
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-box-attribution.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
. "$harness/server-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$harness" python3 -B "$here/verify_attribution.py" "$ch22" "$tmp/instance"
