#!/bin/sh
set -eu
test "$#" -le 1 || exit 2
case "${1:-}" in
    "") checker=verify_candidates.py ;;
    --cancelled) checker=verify_cancelled.py ;;
    --docker) checker=verify_docker.py ;;
    *) echo 'Usage: verify.sh [--cancelled|--docker]' >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
python3 -c 'import sys; sys.exit(0 if __debug__ else "Tests require Python assertions")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-draw-window.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
if test "$checker" = verify_docker.py; then
    driver=${LAB_PYMYSQL_DIR:-$tmp/driver}
    if test -z "${LAB_PYMYSQL_DIR:-}"; then
        python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
            --retries 1 --timeout 12 --target "$driver" -r "$here/requirements.txt"
    fi
    TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker"
    exit
fi
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$binary" "$base" "$aio"
