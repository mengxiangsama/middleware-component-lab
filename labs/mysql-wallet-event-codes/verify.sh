#!/bin/sh
set -eu
test "$#" -le 1
mode=${1:-}
case "$mode" in ""|--snapshot) ;; *) echo 'Usage: verify.sh [--snapshot]' >&2; exit 2 ;; esac
test "$(id -u)" -ne 0
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/wallet-codes.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
command -v java >/dev/null
command -v keytool >/dev/null
command -v javac >/dev/null
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) echo 'Requires Linux x86_64 or macOS arm64' >&2; exit 2 ;;
esac
gav=com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0
jar="$tmp/${gav##*/}.jar"
if test -n "${LAB_CONNECTOR_J_JAR:-}"; then
    cp "$LAB_CONNECTOR_J_JAR" "$jar"
else
    curl -qfLsS --retry 1 --connect-timeout 8 --max-time 45 \
        "https://repo.maven.apache.org/maven2/$gav.jar" -o "$jar"
fi
digest=d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5
if command -v sha256sum >/dev/null; then
    printf '%s  %s\n' "$digest" "$jar" | sha256sum -c -
else
    printf '%s  %s\n' "$digest" "$jar" | shasum -a 256 -c -
fi
LAB_CONNECTOR="$jar" LAB_WALLET_MODE="$mode" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" \
    python3 -B "$lab/check.py" "$binary" "$base" "$aio"
