#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-shipment-tracking.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/../clickhouse-visit-pv-uv/server-env.sh"
python3 -B "$here/verify_tracking.py" "$ch22" "$tmp/instance"
