#!/bin/sh
set -eu
mode=${1:-}
test "$#" -le 1
case "$mode" in
    ""|--mysql|--upload|--receipt) ;;
    *) echo "usage: sh verify.sh [--mysql|--upload|--receipt]" >&2; exit 2 ;;
esac
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/poi-shipment-literal-id.XXXXXX")
trap 'rm -rf -- "$dir"' EXIT
trap 'exit 1' HUP INT TERM
set --
for artifact in \
    org/apache/poi/poi-ooxml/6.0.0/poi-ooxml-6.0.0 \
    org/apache/poi/poi/6.0.0/poi-6.0.0 \
    org/apache/poi/poi-ooxml-lite/6.0.0/poi-ooxml-lite-6.0.0 \
    org/apache/xmlbeans/xmlbeans/5.4.1/xmlbeans-5.4.1 \
    org/apache/commons/commons-compress/1.28.0/commons-compress-1.28.0 \
    org/apache/commons/commons-collections4/4.6.0/commons-collections4-4.6.0 \
    org/apache/commons/commons-math3/3.6.1/commons-math3-3.6.1 \
    commons-codec/commons-codec/1.23.0/commons-codec-1.23.0 \
    commons-io/commons-io/2.22.0/commons-io-2.22.0 \
    com/github/virtuald/curvesapi/1.08/curvesapi-1.08 \
    com/zaxxer/SparseBitSet/1.3/SparseBitSet-1.3 \
    org/apache/logging/log4j/log4j-api/2.26.1/log4j-api-2.26.1
do
    set -- "$@" -o "$dir/${artifact##*/}.jar" "https://repo.maven.apache.org/maven2/$artifact.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --retry 1 --connect-timeout 8 --max-time 20 "$@"
if [ "$mode" = --upload ]; then
    while read -r digest artifact; do
        jar=$dir/${artifact##*/}.jar
        curl -fLsS --retry 1 --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/$artifact.jar" -o "$jar"
        printf '%s  %s\n' "$digest" "$jar" | sha256sum -c -
    done < "$lab/upload-artifacts.txt"
fi
if [ -n "$mode" ]; then
    test "$(id -u)" -ne 0
    test "$(uname -m)" = x86_64
    test "$(uname -s)" = Linux
    here=$(CDPATH= cd -- "$lab/../mysql-commission-settlement" && pwd)
    tmp=$dir
    . "$here/mysql-env.sh"
    connector=mysql-connector-j-8.4.0.jar
    curl -fLsS --connect-timeout 8 --max-time 30 \
       "https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/$connector" -o "$dir/$connector"
    printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$dir/$connector" | sha256sum -c -
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/run_mysql.py" \
       "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$dir" "$mode"
else
    java -cp "$dir/*" "$lab/Verify.java" "$dir/warehouse.xlsx"
fi
