#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ch="$lab/../clickhouse-visit-pv-uv"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/card-close-22.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
. "$ch/server-env.sh"
PYTHONPATH="$ch" PYTHONNOUSERSITE=1 python3 -B "$lab/verify.py" "$ch22" "$tmp/instance"
