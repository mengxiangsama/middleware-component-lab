#!/usr/bin/env bash
set -euo pipefail
if (( $# < 3 )); then
    printf 'usage: bash publish.sh target expected producer [args...]\n' >&2
    exit 64
fi
target=$1 expected=$2
shift 2
stage_dir=$(mktemp -d -- "$(dirname -- "$target")/.shipment.XXXXXXXX")
stage=$stage_dir/candidate.csv
trap 'rm -f -- "$stage"; rmdir -- "$stage_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# A normal foreground command: Bash can observe the producer's exit status.
if "$@" >"$stage"; then
    :
else
    rc=$?
    printf 'manifest producer failed: %s\n' "$rc" >&2
    exit "$rc"
fi
if cmp -s -- "$expected" "$stage"; then
    mv -T -- "$stage" "$target"
else
    rc=$?
    printf 'manifest comparison failed: %s\n' "$rc" >&2
    exit "$rc"
fi
