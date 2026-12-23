#!/bin/sh
set -eu
case "$#:${1:-}" in
  0:|1:--rolling|1:--net|1:--times) ;;
  *) echo 'usage: verify.sh [--rolling|--net|--times]' >&2; exit 2 ;;
esac
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/duckdb-buyer-rollup.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp" -r "$here/requirements.txt"
export PYTHONPATH="$tmp" PYTHONNOUSERSITE=1
unset PYTHONOPTIMIZE
python3 -B "$here/verify.py"
if [ "$#" -eq 1 ]; then
    python3 -B "$here/verify_rolling.py"
fi
if [ "${1:-}" = "--net" ] || [ "${1:-}" = "--times" ]; then
    python3 -B "$here/verify_net_rolling.py"
fi
if [ "${1:-}" = "--times" ]; then
    python3 -B "$here/verify_times.py"
fi
