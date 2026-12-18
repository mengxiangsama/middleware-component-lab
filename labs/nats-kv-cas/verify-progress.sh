#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nats-progress.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
. "$here/../nats-mysql-order-timeout/nats-env.sh"
PYTHONPATH="$nats_driver" PYTHONNOUSERSITE=1 python3 -B "$here/verify_progress.py" "$nats_server" "$tmp/broker"
