#!/bin/sh
set -eu
case "${1:-}" in
    '') test "$#" -eq 0; script=verify_page.py ;;
    --value) test "$#" -eq 1; script=verify_value.py ;;
    --export-scope) test "$#" -eq 1; script=verify_export.py ;;
    --export-mapper) test "$#" -eq 1; script=verify_mapper.py ;;
    --export-grant) test "$#" -eq 1; script=verify_export_grant.py ;;
    --snapshot) test "$#" -eq 1; script=verify_snapshot.py ;;
    --frozen-export) test "$#" -eq 1; script=verify_frozen_export.py ;;
    *) echo "usage: $0 [--value | --export-scope | --export-mapper | --export-grant | --snapshot | --frozen-export]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -s):$(uname -m)" = Linux:x86_64
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-shipment-page-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/mysql-env.sh"
if test "$script" = verify_mapper.py; then
    fetch_jar() {
        path=$1; jar=$2; checksum=$3
        if test ! -r "$jar"; then
            test "$jar" = "$tmp/${path##*/}" || { echo "Preloaded JAR not readable: $jar" >&2; return 1; }
            curl -fLsS --connect-timeout 8 --max-time 30 "https://repo.maven.apache.org/maven2/$path" -o "$jar" ||
            curl -fLsS --connect-timeout 8 --max-time 30 "https://repo1.maven.org/maven2/$path" -o "$jar"
        fi
        printf '%s  %s\n' "$checksum" "$jar" | sha256sum -c -
    }
    mybatis=${LAB_MYBATIS_JAR:-$tmp/mybatis-3.5.19.jar}
    connector=${LAB_CONNECTOR_J_JAR:-$tmp/mysql-connector-j-8.4.0.jar}
    fetch_jar org/mybatis/mybatis/3.5.19/mybatis-3.5.19.jar "$mybatis" \
        93eea616ae355751bd5fbabb57f0732713fbe79f3196f33c51a0aeeb4255862a
    fetch_jar com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar "$connector" \
        d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5
    set -- "$mybatis" "$connector"
else
    set --
fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$script" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$@"
