#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/duckdb-patch-presence.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$tmp/build"
TMPDIR="$tmp/build" python3 -m pip --disable-pip-version-check install --no-cache-dir \
  --only-binary=:all: --retries 1 --timeout 15 --target "$tmp/site" -r "$here/requirements.txt"
PYTHONPATH="$tmp/site" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py"
PYTHONPATH="$tmp/site" PYTHONNOUSERSITE=1 python3 -B "$here/verify_batch.py"
