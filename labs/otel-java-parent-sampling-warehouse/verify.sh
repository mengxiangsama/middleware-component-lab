#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
temp=$(mktemp -d "${TMPDIR:-/tmp}/otel-sampling-parent.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
jars=${LAB_OTEL_JARS:-$temp}
if test -z "${LAB_OTEL_JARS:-}"; then
  v=1.68.0
  base=https://repo.maven.apache.org/maven2/io/opentelemetry
  set --
  for module in api common context sdk-common sdk-trace; do
    name="opentelemetry-$module-$v.jar"
    set -- "$@" -o "$temp/$name" "$base/opentelemetry-$module/$v/$name"
  done
  curl --parallel --parallel-max 5 --fail-early -fLsS --connect-timeout 10 --max-time 23 "$@"
fi
(cd "$jars"; sha256sum -c "$here/SHA256SUMS")
java -cp "$jars/*" "$here/Verify.java"
