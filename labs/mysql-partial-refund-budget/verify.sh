#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
    "") runner=run_lab.py ;;
    --line-allocation) runner=line_allocation.py ;;
    --dispatch-recovery) runner=dispatch_recovery.py ;;
    --dispatch-alipay) runner=dispatch_alipay.py ;;
    --dispatch-http) runner=dispatch_http.py ;;
    --dispatch-retry) runner=dispatch_retry.py ;;
    --dispatch-crash) runner=dispatch_crash.py ;;
    *) echo "usage: verify.sh [--line-allocation|--dispatch-recovery|--dispatch-http|--dispatch-retry|--dispatch-alipay|--dispatch-crash]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-refund-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
set --
if test "$runner" = dispatch_alipay.py; then
    jars="$tmp/jars"
    mkdir "$jars"
    while read -r hash gav; do
        name=${gav##*/}.jar
        curl -fLsS --connect-timeout 8 --max-time 25 "https://repo.maven.apache.org/maven2/$gav.jar" -o "$jars/$name" ||
            curl -fLsS --connect-timeout 8 --max-time 25 "https://repo1.maven.org/maven2/$gav.jar" -o "$jars/$name"
        printf '%s  %s\n' "$hash" "$name" | (cd "$jars" && sha256sum -c -)
    done < "$lab/../alipay-easysdk-app-timeout/artifacts.txt"
    set -- "$jars"
fi
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$runner" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$@"
