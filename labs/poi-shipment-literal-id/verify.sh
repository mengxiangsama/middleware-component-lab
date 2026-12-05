#!/bin/sh
set -eu
lab=$(CDPATH='' cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/poi-shipment-literal-id.XXXXXX")
trap 'rm -f -- "$dir"/*.jar "$dir"/warehouse.xlsx; rmdir -- "$dir"' EXIT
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
java -cp "$dir/*" "$lab/Verify.java" "$dir/warehouse.xlsx"
