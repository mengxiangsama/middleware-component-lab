#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here="$lab/../mysql-commission-settlement"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
. "$here/mysql-env.sh"
mkdir "$tmp/jars"
base=https://repo.maven.apache.org/maven2
curl -fLsS --retry 1 --max-time 35 "$base/com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar" \
    -o "$tmp/jars/mysql-connector-j-8.4.0.jar"
(cd "$tmp/jars"; echo 'd77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5  mysql-connector-j-8.4.0.jar' | sha256sum -c -)
export PYTHONPATH="$driver"
python3 -B "$lab/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp/jars/*"
