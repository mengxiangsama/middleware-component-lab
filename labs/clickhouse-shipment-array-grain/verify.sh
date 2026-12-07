#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/chdb-shipment-grain.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 25 --target "$tmp/deps" -r "$here/requirements.txt"
TMPDIR="$tmp" PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py"
