#!/bin/bash
# For an isolated JDK 21 environment where curl can fetch artifacts but Maven cannot resolve.
set -euo pipefail
lab=$(cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/camel-crash-lab.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
mkdir "$tmp/classes" "$tmp/jars"
jars=${LAB_CAMEL_JARS:-$tmp/jars}
download() {
    local group=$1 art=$2 version=$3 hash=$4 file="$2-$3.jar"
    if [[ -z "${LAB_CAMEL_JARS:-}" ]]; then
        curl -fLsS --connect-timeout 8 --max-time 60 \
          "https://repo.maven.apache.org/maven2/${group//.//}/$art/$version/$file" -o "$jars/$file"
    fi
    printf '%s  %s\n' "$hash" "$jars/$file" | sha256sum -c -
}
pids=()
cp=
while read -r group art version hash; do
    cp+="${cp:+:}$jars/$art-$version.jar"
    download "$group" "$art" "$version" "$hash" &
    pids+=("$!")
    if (( ${#pids[@]} == 6 )); then
        failed=0
        for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
        ((failed == 0)) || exit 1
        pids=()
    fi
done < "$lab/direct-deps.lock"
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
((failed == 0)) || exit 1
java -m jdk.compiler/com.sun.tools.javac.Main -source 17 -target 17 -classpath "$cp" \
  -d "$tmp/classes" "$lab"/src/test/java/io/github/middlewarelab/cameljdbcdedup/*.java
java -Djava.io.tmpdir="$tmp" -cp "$cp:$tmp/classes" org.junit.platform.console.ConsoleLauncher \
  execute --select-package io.github.middlewarelab.cameljdbcdedup --details tree
