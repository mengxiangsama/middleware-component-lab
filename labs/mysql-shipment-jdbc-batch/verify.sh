#!/bin/sh
set -eu
test "$(id -u)" -ne 0
test "$(uname -sm)" = 'Linux x86_64'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-shipment-jdbc-batch.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
jar=mysql-connector-j-8.4.0.jar
url="com/mysql/mysql-connector-j/8.4.0/$jar"
curl -fLsS --retry 1 --connect-timeout 10 --max-time 40 "https://repo.maven.apache.org/maven2/$url" -o "$tmp/$jar" ||
curl -fLsS --retry 1 --connect-timeout 10 --max-time 40 "https://repo1.maven.org/maven2/$url" -o "$tmp/$jar"
printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$tmp/$jar" | sha256sum -c -
export LAB_JDBC_JAR="$tmp/$jar"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
