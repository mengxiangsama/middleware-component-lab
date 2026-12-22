#!/bin/sh
set -eu
unset PYTHONOPTIMIZE PYTHONPATH PYTHONSAFEPATH
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/duckdb-retention.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir \
    --no-deps --no-compile --retries 1 --timeout 20 --target "$tmp" duckdb==1.4.4
export PYTHONPATH="$tmp" PYTHONNOUSERSITE=1
python3 -B "$here/verify.py"
python3 -B "$here/verify_windows.py"
python3 -B "$here/verify_publication.py"
python3 -B "$here/verify_calendar.py"
python3 -B "$here/verify_snapshots.py"
python3 -B "$here/verify_accounts.py"
python3 -B "$here/verify_transfers.py"
