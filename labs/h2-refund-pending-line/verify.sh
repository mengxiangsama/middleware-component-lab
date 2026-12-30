#!/bin/sh
set -eu
mode=baseline
if [ "$#" -eq 1 ] && [ "$1" = --restart ]; then
    mode=restart
elif [ "$#" -eq 1 ] && [ "$1" = --crash ]; then
    mode=crash
elif [ "$#" -eq 1 ] && [ "$1" = --commit-cut ]; then
    mode=commit-cut
elif [ "$#" -eq 1 ] && [ "$1" = --zero-cash ]; then
    mode=zero-cash
elif [ "$#" -eq 1 ] && [ "$1" = --shared-payment ]; then
    mode=shared-payment
elif [ "$#" -eq 1 ] && [ "$1" = --batch ]; then
    mode=batch
elif [ "$#" -eq 1 ] && [ "$1" = --split ]; then
    mode=split
elif [ "$#" -eq 1 ] && [ "$1" = --split-crash ]; then
    mode=split-crash
elif [ "$#" -eq 1 ] && [ "$1" = --identity ]; then
    mode=identity
elif [ "$#" -eq 1 ] && [ "$1" = --orphan ]; then
    mode=orphan
elif [ "$#" -eq 1 ] && [ "$1" = --busy ]; then
    mode=busy
elif [ "$#" -ne 0 ]; then
    echo 'usage: verify.sh [--restart | --crash | --commit-cut | --zero-cash | --shared-payment | --batch | --split | --split-crash | --identity | --busy | --orphan]' >&2
    exit 2
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/h2-refund-line.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
url=https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar
if [ -n "${H2_JAR:-}" ]; then
    cp -- "$H2_JAR" "$tmp/h2.jar"
else
    curl -qfLsS --proto '=https' --max-time 120 "$url" -o "$tmp/h2.jar"
fi
digest=8dae62d22db8982c3dcb3826edb9c727c5d302063a67eef7d63d82de401f07d3
if command -v sha256sum >/dev/null 2>&1; then
    (cd "$tmp" && echo "$digest  h2.jar" | sha256sum -c -)
else
    (cd "$tmp" && echo "$digest  h2.jar" | shasum -a 256 -c -)
fi
mkdir "$tmp/classes"
javac --class-path "$tmp/h2.jar" -d "$tmp/classes" \
    "$here/Verify.java" "$here/CrashRecovery.java" "$here/CommitDisconnect.java" \
    "$here/ZeroCash.java" "$here/SharedPayment.java" "$here/BatchRefund.java" "$here/VerifyBatch.java" "$here/VerifySplit.java" "$here/SplitRecovery.java" "$here/VerifyIdentity.java" "$here/VerifyBusy.java" "$here/VerifyOrphan.java" "$here/RestorePointer.java"
if [ "$mode" = orphan ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" VerifyOrphan "$here/schema.sql" "$tmp/orphan"
elif [ "$mode" = busy ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" VerifyBusy "$here/schema.sql" "$tmp/busy"
elif [ "$mode" = identity ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" VerifyIdentity "$here/schema.sql" "$tmp"
elif [ "$mode" = split-crash ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" SplitRecovery "$here/schema.sql" "$tmp"
elif [ "$mode" = split ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" VerifySplit "$here/schema.sql" "$tmp/split"
elif [ "$mode" = batch ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" VerifyBatch "$here/schema.sql" "$tmp/batch"
elif [ "$mode" = shared-payment ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" SharedPayment "$here/schema.sql" "$tmp/shared"
elif [ "$mode" = zero-cash ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" ZeroCash "$here/schema.sql" "$tmp/zero"
elif [ "$mode" = commit-cut ]; then
    java -Dh2.bindAddress=127.0.0.1 --class-path "$tmp/classes:$tmp/h2.jar" CommitDisconnect "$here/schema.sql" "$tmp"
elif [ "$mode" = crash ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" CrashRecovery "$here/schema.sql" "$tmp"
elif [ "$mode" = restart ]; then
    java --class-path "$tmp/classes:$tmp/h2.jar" Verify --restart "$here/schema.sql" "$tmp/refunds"
else
    java --class-path "$tmp/classes:$tmp/h2.jar" Verify "$here/schema.sql"
fi
echo 'CLEANUP: wrapper removes H2 JAR, compiled classes and isolated file database'
