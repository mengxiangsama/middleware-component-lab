#!/bin/sh
set -eu
# The checks below depend on Python assertions, including in the RR counterexample.
unset PYTHONOPTIMIZE
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-invite-rank.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test "$(id -u)" -ne 0
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64)
        . "$here/mysql-macos-env.sh"
        ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/ranking.py" "$binary" "$base" "$aio"
