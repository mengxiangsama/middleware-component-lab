#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/chdb-visit.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
deps=${LAB_CHDB_DEPS:-"$tmp/deps"}
if [ -z "${LAB_CHDB_DEPS:-}" ]; then
    python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 25 --target "$deps" -r "$here/requirements.txt"
fi
TMPDIR="$tmp" PYTHONPATH="$deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py"
