#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/rapidfuzz-card.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp" -r "$here/requirements.txt"
PYTHONPATH="$tmp" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py"
PYTHONPATH="$tmp" PYTHONNOUSERSITE=1 python3 -B "$here/verify_identity.py"
if [ "${1:-}" = "--page" ]; then
    (cd "$here/../go-card-feed-intake" && GOTOOLCHAIN=local GOPROXY=off go build -o "$tmp/grade-page" ./cmd/grade-page)
    PYTHONPATH="$tmp" PYTHONNOUSERSITE=1 python3 -B "$here/verify_page.py" "$tmp/grade-page"
    PYTHONPATH="$tmp" PYTHONNOUSERSITE=1 python3 -B "$here/verify_tags.py" "$tmp/grade-page"
fi
