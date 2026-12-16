#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/settlement-filter.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
fetch() {
    url=$1; dst=$tmp/${url##*/}
    curl -fLsS --connect-timeout 8 --max-time 20 "https://repo.maven.apache.org/maven2/$url" -o "$dst" ||
        curl -fLsS --connect-timeout 8 --max-time 20 "https://repo1.maven.org/maven2/$url" -o "$dst"
    printf '%s  %s\n' "$2" "$dst" | sha256sum -c -
}
fetch org/mybatis/mybatis/3.5.19/mybatis-3.5.19.jar \
  93eea616ae355751bd5fbabb57f0732713fbe79f3196f33c51a0aeeb4255862a
fetch com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar \
  d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" \
    "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$tmp"
