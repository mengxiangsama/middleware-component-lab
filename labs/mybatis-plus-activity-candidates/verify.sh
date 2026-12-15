#!/bin/sh
set -eu
test "$(id -u)" -ne 0
case "${1:-}" in
    "") mode=base ;;
    --pages) mode=pages ;;
    --snapshot) mode=snapshot ;;
    *) echo "usage: verify.sh [--pages|--snapshot]" >&2; exit 2 ;;
esac
test "$#" -le 1
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/activity-candidates.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        checksum() { sha256sum -c -; }
        ;;
    Darwin:arm64)
        . "$here/mysql-macos-env.sh"
        checksum() { shasum -a 256 -c -; }
        ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac

fetch_jar() {
    curl -fLsS --connect-timeout 8 --max-time 30 "https://repo.maven.apache.org/maven2/$1" -o "$tmp/${1##*/}"
    printf '%s  %s\n' "$2" "$tmp/${1##*/}" | checksum
}
fetch_jar com/baomidou/mybatis-plus-core/3.5.16/mybatis-plus-core-3.5.16.jar \
    add88c06bb615b27850fd874c20d57f6740df2c43ed9679fc7c38675ffdb4fcf
fetch_jar com/baomidou/mybatis-plus-annotation/3.5.16/mybatis-plus-annotation-3.5.16.jar \
    c6ddb7df1bd75440ba31711481c3fed82974233daad0fe41558d8a7a04be3e5e
fetch_jar org/mybatis/mybatis/3.5.19/mybatis-3.5.19.jar \
    93eea616ae355751bd5fbabb57f0732713fbe79f3196f33c51a0aeeb4255862a
fetch_jar com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar \
    d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5
if [ "$mode" = pages ]; then
    fetch_jar com/baomidou/mybatis-plus-extension/3.5.16/mybatis-plus-extension-3.5.16.jar \
        9db799ae0dc261b1cb6bc0bd49b62c32086e2ac6efe165cc6bc25adc98fe081f
    fetch_jar com/baomidou/mybatis-plus-jsqlparser/3.5.16/mybatis-plus-jsqlparser-3.5.16.jar \
        451e068e40009e8c9faa5e730dc0e662952ac0eeab1b7abd0bdec83534598cca
    fetch_jar com/baomidou/mybatis-plus-jsqlparser-common/3.5.16/mybatis-plus-jsqlparser-common-3.5.16.jar \
        e4e2754e45c2cafd1c2319e41515846fa20542a61b1c2a4b22db3a151f5aee68
    fetch_jar com/github/jsqlparser/jsqlparser/5.2/jsqlparser-5.2.jar \
        e10ade9feefcfb9ab1b8e33d9222b992b4ef2f494537edc4180494188a0c39a5
    fetch_jar org/slf4j/slf4j-api/1.7.36/slf4j-api-1.7.36.jar \
        d3ef575e3e4979678dc01bf1dcce51021493b4d11fb7f1be8ad982877c16a1c0
    fetch_jar org/slf4j/slf4j-simple/1.7.36/slf4j-simple-1.7.36.jar \
        2f39bed943d624dfa8f4102d0571283a10870b6aa36f197a8a506f147010c10f
fi
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run.py" \
    "$mode" "$binary" "$base" "$aio" "$tmp"/*.jar
