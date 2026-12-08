#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
# A normal single Broker also listens on an HA port. Run only in a loopback-only namespace.
interfaces=$(awk -F: 'NR>2 { gsub(/[[:space:]]/,"",$1); print $1 }' /proc/net/dev)
if [ "$interfaces" != lo ]; then
    echo "Use an isolated Linux network namespace with only loopback; no Broker was started." >&2
    exit 2
fi
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/rocketmq-order-timeout-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
dist=rocketmq-all-5.3.4-bin-release
if [ -n "${LAB_ROCKETMQ_HOME:-}" ]; then
    rocket_home=$LAB_ROCKETMQ_HOME
else
    zip=$tmp/$dist.zip
    curl -fLsS --connect-timeout 8 --max-time 45 \
      "https://downloads.apache.org/rocketmq/5.3.4/$dist.zip" -o "$zip" ||
    curl -fLsS --connect-timeout 8 --max-time 70 \
      "https://mirrors.ibiblio.org/pub/mirrors/apache/rocketmq/5.3.4/$dist.zip" -o "$zip"
    printf '%s  %s\n' 88508d5480421ce1582e56aa2e3b6e28ea6b88418cf618fd79a78f996a7ae853ee1ea98780377235ed396ce2bc82b4f3d88a838c72076760466702d881bfc6ae "$zip" |
      sha512sum -c -
    unzip -q "$zip" -d "$tmp"
    rocket_home=$tmp/$dist
fi
test -r "$rocket_home/lib/rocketmq-broker-5.3.4.jar"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here:$mysql_lab" python3 -B \
    "$lab/integration.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$rocket_home"
