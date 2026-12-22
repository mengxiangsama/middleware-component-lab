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
jars=${LAB_REPORT_JARS:-"$tmp/jars"}
if test -z "${LAB_REPORT_JARS:-}"; then
    mkdir "$jars"
    for artifact in com/zaxxer/HikariCP/7.1.0/HikariCP-7.1.0 \
        org/slf4j/slf4j-api/2.0.17/slf4j-api-2.0.17 \
        com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0; do
        curl -fLsS --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/$artifact.jar" -o "$jars/${artifact##*/}.jar"
    done
fi
(
    cd "$jars"
    sha256sum -c <<'SUM'
2be45c641b841e81df87292e181f2c203500c5f0e9a1676f135927387f3cf40b  HikariCP-7.1.0.jar
d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5  mysql-connector-j-8.4.0.jar
7b751d952061954d5abfed7181c1f645d336091b679891591d63329c622eb832  slf4j-api-2.0.17.jar
SUM
)
cp="$jars/HikariCP-7.1.0.jar:$jars/mysql-connector-j-8.4.0.jar:$jars/slf4j-api-2.0.17.jar"
PYTHONPATH="$driver:$here" python3 -B "$lab/check.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$cp"
