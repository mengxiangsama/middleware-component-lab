#!/bin/sh
set -eu
case "$#:${1:-}" in
    0:) checker=integration.py ;;
    1:--max-deliver) checker=verify_max_deliver.py ;;
    1:--advisory-store) checker=verify_advisory_store.py ;;
    1:--incident) checker=verify_incident.py ;;
    1:--quarantine) checker=verify_quarantine.py ;;
    1:--unidentified) checker=verify_unidentified.py ;;
    1:--archive-generation) checker=verify_archive_generation.py ;;
    *) echo "Usage: $0 [--max-deliver|--advisory-store|--incident|--quarantine|--unidentified|--archive-generation]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
python3 -c 'import sys; sys.exit(0 if __debug__ and sys.version_info >= (3, 11) else "Requires Python 3.11+ with assertions enabled")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-mysql-timeout-pkg.XXXXXXXX")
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
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
. "$lab/nats-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$nats_driver:$here:$mysql_lab" python3 -B \
    "$lab/$checker" "$binary" "$base" "$aio" "$nats_server"
