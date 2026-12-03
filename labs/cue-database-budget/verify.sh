#!/bin/sh
set -eu

cue_bin=${CUE_BIN:-cue}
lab_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
schema="$lab_dir/budget.cue"

check_valid() {
    fixture="$lab_dir/fixtures/$1"
    expected=$2
    "$cue_bin" vet -c "$schema" "$fixture"
    planned=$("$cue_bin" export "$schema" "$fixture" -e plannedConnections)
    if [ "$planned" != "$expected" ]; then
        printf '%s: expected %s connections, got %s\n' "$1" "$expected" "$planned" >&2
        exit 1
    fi
    printf '%s: accepted, plannedConnections=%s\n' "$1" "$planned"
}

check_invalid() {
    name=$1
    fixture="$lab_dir/fixtures/$name"
    shift
    if output=$("$cue_bin" vet -c "$schema" "$fixture" 2>&1); then
        printf '%s: unexpectedly accepted\n' "$name" >&2
        exit 1
    fi
    for expected in "$@"; do
        if ! printf '%s\n' "$output" | grep -Fq "$expected"; then
            printf '%s: missing diagnostic: %s\n%s\n' "$name" "$expected" "$output" >&2
            exit 1
        fi
        printf '%s: rejected, %s\n' "$name" "$expected"
    done
}

check_valid production.yaml 72
check_invalid oversubscribed.yaml 'plannedConnections: invalid value 120 (out of bound <=100)'
check_valid resized.yaml 100
check_invalid invalid-minimum.yaml \
    'replicas: invalid value 0 (out of bound >=1)' \
    'poolMaxPerReplica: invalid value 0 (out of bound >=1)' \
    'databaseConnectionBudget: invalid value 0 (out of bound >=1)'
