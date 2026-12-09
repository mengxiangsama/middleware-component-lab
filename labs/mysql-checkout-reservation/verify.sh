#!/bin/sh
set -eu
test "$#" -le 1
case "${1:-}" in
    ""|--lifecycle|--late-payment|--lock-retry|--commit-gap) ;;
    *) printf 'usage: %s [--lifecycle|--late-payment|--lock-retry|--commit-gap]\n' "$0" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-checkout-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
if test -n "${LAB_CONNECTOR_J_JAR:-}"; then
    jar=$LAB_CONNECTOR_J_JAR
else
    name=mysql-connector-j-8.4.0.jar
    jar=$tmp/$name
    artifact="com/mysql/mysql-connector-j/8.4.0/$name"
    curl -fLsS --retry 1 --retry-delay 1 --connect-timeout 12 --max-time 30 \
      "https://repo.maven.apache.org/maven2/$artifact" -o "$jar" ||
    curl -fLsS --connect-timeout 10 --max-time 30 \
      "https://repo1.maven.org/maven2/$artifact" -o "$jar"
fi
printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B \
    "$lab/run_jdbc.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar" "$@"
