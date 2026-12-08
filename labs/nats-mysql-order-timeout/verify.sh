#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-mysql-timeout-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
mysql_lab=$(CDPATH= cd -- "$lab/../mysql-order-timeout" && pwd)
if test -n "${LAB_NATS_SERVER:-}"; then
    nats_server=$LAB_NATS_SERVER
else
    asset=nats-server-v2.15.3-linux-amd64.tar.gz
    curl -fLsS --connect-timeout 8 --max-time 65 \
      "https://github.com/nats-io/nats-server/releases/download/v2.15.3/$asset" -o "$tmp/$asset"
    (
        cd "$tmp"
        printf '%s  %s\n' 32e18c1e78d7ef4f86e483070eef3abb2647c3d4d67e29668077c7ad81da0797 "$asset" | sha256sum -c -
        tar -xzf "$asset"
    )
    nats_server=$tmp/nats-server-v2.15.3-linux-amd64/nats-server
fi
if test -n "${LAB_NATSPY_DIR:-}"; then
    nats_driver=$LAB_NATSPY_DIR
else
    nats_driver=$tmp/nats-driver
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$nats_driver" nats-py==2.13.0
fi
test -x "$nats_server"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$nats_driver:$here:$mysql_lab" python3 -B \
    "$lab/integration.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$nats_server"
