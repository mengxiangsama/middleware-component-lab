#!/bin/sh
set -eu
case "${1:-}" in
    "") checker=verify_ranking.py ;;
    --feed) checker=verify_feed.py ;;
    --snapshot) checker=verify_snapshot.py ;;
    *) echo "Usage: $0 [--feed|--snapshot]" >&2; exit 2 ;;
esac
test "$#" -le 1
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-card-grade-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
set -- "$binary" "$base" "$aio"
if [ "$checker" = verify_feed.py ]; then
    (
        cd "$lab/../go-card-feed-intake"
        export GOCACHE="$tmp/build" GOPATH="$tmp/gopath" GOTMPDIR="$tmp"
        export GOTOOLCHAIN=local GOPROXY=off GOWORK=off GOENV=off CGO_ENABLED=0
        unset GOOS GOARCH GOFLAGS
        go build -trimpath -buildvcs=false -o "$tmp/grade-page" ./cmd/grade-page
    )
    set -- "$@" "$tmp/grade-page"
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$checker" "$@"
