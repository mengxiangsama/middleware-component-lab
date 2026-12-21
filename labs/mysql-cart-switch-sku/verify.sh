#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
. "$here/mysql-env.sh"
if test -n "${LAB_CONNECTOR_J:-}"; then
    jar=$LAB_CONNECTOR_J
else
    jar="$tmp/mysql-connector-j-8.4.0.jar"
    curl -fLsS --connect-timeout 8 --max-time 30 \
      https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar \
      -o "$jar"
fi
printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
PYTHONPATH="$driver:$here" python3 -B "$lab/check.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar"
