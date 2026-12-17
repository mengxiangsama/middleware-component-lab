#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) runner=verify.py ;;
    1:--snapshot) runner=verify_snapshot.py ;;
    1:--source-policy) runner=verify_source_policy.py ;;
    *) echo "usage: $0 [--snapshot|--source-policy]" >&2; exit 2 ;;
esac
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ch="$lab/../clickhouse-visit-pv-uv"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/card-close-22.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
. "$ch/server-env.sh"
PYTHONPATH="$ch" PYTHONNOUSERSITE=1 python3 -B "$lab/$runner" "$ch22" "$tmp/instance"
