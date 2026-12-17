#!/bin/sh
set -eu
python3 -c 'import sys; sys.exit(0 if __debug__ else "Requires assertions enabled")'
case "$#:${1:-}" in
    0:) entry=verify_attribution.py ;;
    1:--closed-report) entry=verify_closed_report.py ;;
    *) exit 2 ;;
esac
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
harness=$here/../clickhouse-visit-pv-uv
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-box-attribution.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
. "$harness/server-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$harness" python3 -B "$here/$entry" "$ch22" "$tmp/instance"
