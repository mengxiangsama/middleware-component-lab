#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
common=$lab/../clickhouse-visit-pv-uv
tmp=$(mktemp -d "${TMPDIR:-/tmp}/clickhouse-pay-publish.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$common/server-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$common" TMPDIR="$tmp" python3 -B "$lab/verify_publishers.py" "$ch22" "$tmp"
