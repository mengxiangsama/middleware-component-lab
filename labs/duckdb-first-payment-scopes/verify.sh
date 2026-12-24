#!/bin/sh
set -eu
unset PYTHONOPTIMIZE
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/duckdb-first-payment.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp" -r "$here/requirements.txt"
export PYTHONPATH="$tmp" PYTHONNOUSERSITE=1
python3 -B "$here/verify.py"
python3 -B "$here/verify_replay.py"
python3 -B "$here/verify_identity.py"
python3 -B "$here/verify_void_keys.py"
python3 -B "$here/verify_owner.py"
python3 -B "$here/verify_first_product.py"
