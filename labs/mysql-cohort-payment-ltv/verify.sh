#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
  "") example=verify_ltv.py ;;
  --channels) example=verify_channel_ltv.py ;;
  --dashboard) example=verify_dashboard.py ;;
  --net) example=verify_net.py ;;
  --cumulative-net) example=verify_cumulative_net.py ;;
  --refund-time) example=verify_refund_time.py ;;
  --published) example=verify_published_ltv.py ;;
  --zoned) example=verify_zoned_ltv.py ;;
  *) echo "usage: verify.sh [--channels|--dashboard|--net|--cumulative-net|--refund-time|--published|--zoned]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-cohort-ltv-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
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
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$example" "$binary" "$base" "$aio"
