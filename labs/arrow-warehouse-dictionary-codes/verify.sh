#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/arrow-warehouse-dictionary.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir \
  --retries 1 --timeout 15 --target "$tmp/deps" 'pyarrow==26.0.1'
TMPDIR="$tmp" PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py"
