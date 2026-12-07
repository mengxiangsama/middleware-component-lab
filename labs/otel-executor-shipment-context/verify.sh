#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/otel-executor-context.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
v=1.68.0
base=https://repo.maven.apache.org/maven2/io/opentelemetry
set --
for module in api common context sdk-common sdk-trace sdk-testing; do
  file="opentelemetry-$module-$v.jar"
  set -- "$@" -o "$tmp/$file" "$base/opentelemetry-$module/$v/$file"
done
curl --parallel --parallel-max 5 --fail-early -fLsS --retry 1 --connect-timeout 10 --max-time 19 "$@"
java -cp "$tmp/*" "$here/Verify.java"
