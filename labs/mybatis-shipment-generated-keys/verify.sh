#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/mybatis-shipment-keys.XXXXXX")
cleanup() {
    rm -f -- "$dir"/h2.jar "$dir"/mybatis.jar
    rmdir -- "$dir"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
download() {
    curl -fLsS --retry 1 --connect-timeout 8 --max-time 20 \
        "https://repo.maven.apache.org/maven2/$1" -o "$dir/$2"
}
download org/mybatis/mybatis/3.5.19/mybatis-3.5.19.jar mybatis.jar
download com/h2database/h2/2.3.232/h2-2.3.232.jar h2.jar
java -cp "$dir/*" "$lab/Verify.java"
