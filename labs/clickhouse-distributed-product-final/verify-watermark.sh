#!/bin/sh
set -eu
lab=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH='' cd -- "$lab/../clickhouse-visit-pv-uv" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ch-cutoff.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
. "$here/server-env.sh"
PYTHONPATH="$here" python3 -B "$lab/verify_watermark.py" "$ch22" "$tmp/instance"
