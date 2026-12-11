#!/bin/sh
set -eu
test "$#" -eq 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/spring-filter-outage.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
if [ -n "${LAB_REDIS_SERVER:-}" ] && [ -n "${LAB_REDIS_CLI:-}" ]; then
    redis=$LAB_REDIS_SERVER
    cli=$LAB_REDIS_CLI
else
    archive=redis-7.4.12.tar.gz
    curl -fLsS --connect-timeout 10 --max-time 45 "https://download.redis.io/releases/$archive" -o "$tmp/$archive"
    (
        cd "$tmp"
        printf '%s  %s\n' 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 "$archive" | sha256sum -c -
        tar -xzf "$archive"
        if ! make -C redis-7.4.12 -j4 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server redis-cli > redis-build.log 2>&1; then
            tail -60 redis-build.log >&2
            exit 1
        fi
    )
    redis=$tmp/redis-7.4.12/src/redis-server
    cli=$tmp/redis-7.4.12/src/redis-cli
fi
test -x "$redis"
test -x "$cli"
jars=${LAB_SESSION_FILTER_JARS:-"$tmp/jars"}
mkdir -p "$tmp/jars"
if test -z "${LAB_SESSION_FILTER_JARS:-}"; then
    xargs -P8 -n2 sh -ec '
        dir=$1; hash=$2; gav=$3
        file=$dir/${gav##*/}.jar
        curl -fLsS --retry 1 --connect-timeout 8 --max-time 28 \
            "https://repo.maven.apache.org/maven2/$gav.jar" -o "$file"
        printf "%s  %s\n" "$hash" "$file" | sha256sum -c -
    ' sh "$jars" < "$lab/artifacts.txt"
fi
while read -r hash gav; do
    printf '%s  %s\n' "$hash" "$jars/${gav##*/}.jar" | sha256sum -c - >/dev/null
done < "$lab/artifacts.txt"
python3 -B -u "$lab/verify_fault.py" "$redis" "$cli" "$tmp" "$jars"
