#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/maven-resource-delimiters.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
cd "$tmp"
bundle=apache-maven-3.9.11-bin.zip
base=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.11
curl -fLsS --max-time 20 "$base/$bundle" -o "$bundle"
curl -fLsS --max-time 12 "$base/$bundle.sha512" -o digest
printf '%s  %s\n' "$(cat digest)" "$bundle" | sha512sum -c -
unzip -q "$bundle"
printf '%s\n' '<settings xmlns="http://maven.apache.org/SETTINGS/1.2.0"/>' > empty-settings.xml
mvn="$tmp/apache-maven-3.9.11/bin/mvn"
export MAVEN_SKIP_RC=true MAVEN_ARGS=
maven() {
    "$mvn" -B -ntp -s "${LAB_MAVEN_SETTINGS:-$tmp/empty-settings.xml}" -gs "$tmp/empty-settings.xml" \
        -Dmaven.repo.local="$tmp/repo" -f "$lab/pom.xml" -DWAREHOUSE_ENDPOINT=https://build.invalid \
        "$@" org.apache.maven.plugins:maven-resources-plugin:3.3.1:resources
}
maven -Dlab.default.delimiters=true -Dlab.output="$tmp/bad"
maven -Dlab.output="$tmp/good"
grep -Fx 'shipment.build-version=1.2.3' "$tmp/bad/application.properties"
grep -Fx 'shipment.build-version=1.2.3' "$tmp/good/application.properties"
grep -Fx 'shipment.warehouse-endpoint=https://build.invalid' "$tmp/bad/application.properties"
grep -Fx 'shipment.warehouse-endpoint=${WAREHOUSE_ENDPOINT}' "$tmp/good/application.properties"
test ! -e "$lab/target"
