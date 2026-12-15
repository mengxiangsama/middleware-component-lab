#!/bin/sh
set -eu
test "$#" -eq 0
test "$(id -u)" -ne 0
unset PYTHONOPTIMIZE
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
shared=$lab/../redis-mysql-shipment-trim-recovery
. "$shared/isolated-env.sh"
PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here:$shared" python3 -B "$lab/verify_cart.py" \
    "$binary" "$base" "$aio" "$redis" "$cli" "$tmp"
