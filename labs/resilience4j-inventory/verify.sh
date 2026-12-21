#!/bin/sh
set -eu

case "${1:-}" in
    "") ;;
    --proxy)
        case "${NGINX_BIN:-}" in
            /*) test -x "$NGINX_BIN" || { echo "NGINX_BIN must be executable" >&2; exit 2; } ;;
            *) echo "Set NGINX_BIN to an absolute path to nginx" >&2; exit 2 ;;
        esac
        ;;
    *) echo "usage: verify.sh [--proxy]" >&2; exit 2 ;;
esac

lab_dir=$(cd -- "$(dirname -- "$0")" && pwd)
demo_dir=$(mktemp -d "${TMPDIR:-/tmp}/inventory.XXXXXXXX")
trap 'rm -rf -- "$demo_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
central=https://repo.maven.apache.org/maven2

dependency() {
    jar="$2-$3.jar"
    if [ -n "${RESILIENCE4J_JARS:-}" ]; then
        cp "$RESILIENCE4J_JARS/$jar" "$demo_dir/$jar"
    else
        curl -fsSL --retry 3 --max-time 30 -o "$demo_dir/$jar" "$central/$1/$2/$3/$jar"
    fi
}

for module in circuitbreaker retry bulkhead core; do
    dependency io/github/resilience4j "resilience4j-$module" 2.3.0
done
for artifact in slf4j-api slf4j-nop; do
    dependency org/slf4j "$artifact" 1.7.30
done

bin=${JAVA_HOME:+"$JAVA_HOME/bin/"}
"${bin}javac" -encoding UTF-8 --release 17 -cp "$demo_dir/*" -d "$demo_dir" \
    "$lab_dir/InventoryReader.java" "$lab_dir/InventoryProtectionDemo.java"
"${bin}java" -cp "$demo_dir:$demo_dir/*" InventoryProtectionDemo

if [ "${1:-}" = --proxy ]; then
    "${bin}javac" -encoding UTF-8 --release 17 -cp "$demo_dir:$demo_dir/*" -d "$demo_dir" \
        "$lab_dir/ProxyReadDemo.java"
    mkdir "$demo_dir/edge"
    python3 -B "$lab_dir/../nginx-stock-read-fallback/verify_reader.py" \
        "$NGINX_BIN" "$demo_dir/edge" "${bin}java" "$demo_dir:$demo_dir/*"
fi
