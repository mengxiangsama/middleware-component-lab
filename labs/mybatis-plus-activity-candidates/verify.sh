#!/bin/sh
set -eu
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/activity-candidates.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"

fetch_jar() {
    curl -fLsS --connect-timeout 8 --max-time 30 "https://repo.maven.apache.org/maven2/$1" -o "$tmp/${1##*/}"
    printf '%s  %s\n' "$2" "$tmp/${1##*/}" | sha256sum -c -
}
fetch_jar com/baomidou/mybatis-plus-core/3.5.16/mybatis-plus-core-3.5.16.jar \
    add88c06bb615b27850fd874c20d57f6740df2c43ed9679fc7c38675ffdb4fcf
fetch_jar com/baomidou/mybatis-plus-annotation/3.5.16/mybatis-plus-annotation-3.5.16.jar \
    c6ddb7df1bd75440ba31711481c3fed82974233daad0fe41558d8a7a04be3e5e
fetch_jar org/mybatis/mybatis/3.5.19/mybatis-3.5.19.jar \
    93eea616ae355751bd5fbabb57f0732713fbe79f3196f33c51a0aeeb4255862a
fetch_jar com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar \
    d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp"/*.jar
