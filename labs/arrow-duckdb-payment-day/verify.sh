#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/parquet-payment-day.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
    --retries 1 --timeout 15 --target "$tmp/deps" -r "$lab/requirements.txt"
PYTHONPATH="$tmp/deps" python3 -B "$lab/check.py"
PYTHONPATH="$tmp/deps" python3 -B "$lab/verify_contract.py"
PYTHONPATH="$tmp/deps" python3 -B "$lab/verify_manifest.py"
PYTHONPATH="$tmp/deps" python3 -B "$lab/verify_partitions.py"
