#!/bin/sh
set -eu
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --claim ]; }; then
    echo "usage: sh verify.sh [--claim]" >&2
    exit 2
fi
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/label-queue.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
tmp=$(CDPATH= cd -- "$tmp" && pwd)

if [ -n "${H2_JAR:-}" ]; then
    cp -- "$H2_JAR" "$tmp/h2.jar"
else
    curl -q -fsSL --proto '=https' --max-time 60 \
        https://repo.maven.apache.org/maven2/com/h2database/h2/2.4.240/h2-2.4.240.jar \
        -o "$tmp/h2.jar"
fi
if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum < "$tmp/h2.jar")
else
    actual=$(shasum -a 256 < "$tmp/h2.jar")
fi
if [ "${actual%% *}" != 29b70e427cc1c40cdc376283adbb0cc62853073797bb5fe5761f81fe73d57ce0 ]; then
    echo 'H2 2.4.240 checksum mismatch' >&2
    exit 1
fi

javac --release 21 --add-modules jdk.httpserver -d "$tmp" "$lab/LabelQueue.java" "$lab/VerifyQueue.java"
for mode in exercise reopen; do
    java --add-modules jdk.httpserver -cp "$tmp:$tmp/h2.jar" VerifyQueue "$mode" "$tmp/db" "$lab/schema.sql"
done

if [ "$#" -eq 0 ]; then exit 0; fi
cp_path="$tmp:$tmp/h2.jar"
javac --release 21 --add-modules jdk.httpserver -cp "$cp_path" -d "$tmp" "$lab/VerifyClaim.java"
run_claim() {
    java --add-modules jdk.httpserver -cp "$cp_path" VerifyClaim "$1" "$tmp/$2"
}
# Each fixture starts with a copy of the same fully closed database from the HTTP test.
for mode in replace-first claim-first two-desks corrupt before after; do
    cp -- "$tmp/db.mv.db" "$tmp/$mode.mv.db"
    case "$mode" in
        before|after)
            if [ "$mode" = before ]; then expected=71; else expected=72; fi
            status=0
            run_claim "$mode" "$mode" || status=$?
            if [ "$status" -ne "$expected" ]; then
                echo "unexpected $mode exit $status" >&2
                exit 1
            fi
            run_claim "recover-$mode" "$mode"
            ;;
        *) run_claim "$mode" "$mode" ;;
    esac
done
