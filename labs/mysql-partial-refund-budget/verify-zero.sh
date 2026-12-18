#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
shared="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/zero-return.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
unset PYTHONOPTIMIZE PYTHONPATH PYTHONSAFEPATH
export PYTHONNOUSERSITE=1
python3 -m pip --disable-pip-version-check install --quiet --no-deps --no-compile \
  --no-cache-dir --only-binary=:all: --target "$tmp" --retries 1 --timeout 15 -r "$shared/requirements.txt"
TMPDIR="$tmp" PYTHONPATH="$tmp:$shared" python3 -B -u "$lab/verify_zero.py"
