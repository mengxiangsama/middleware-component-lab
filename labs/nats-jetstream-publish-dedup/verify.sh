#!/bin/sh
set -eu

lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
nats_binary=${NATS_SERVER:-nats-server}
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/mcl-nats-pubdedup.XXXXXX")
server_pid=
cleanup() {
    if [ -n "$server_pid" ]; then
        kill "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
    rm -rf "$run_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

"$nats_binary" -a 127.0.0.1 -p -1 -js -sd "$run_dir/data" \
    --ports_file_dir "$run_dir" >"$run_dir/nats.log" 2>&1 &
server_pid=$!
ports_file="$run_dir/${nats_binary##*/}_$server_pid.ports"

attempt=0
until [ -s "$ports_file" ]; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 15 ] || ! kill -0 "$server_pid" 2>/dev/null; then
        cat "$run_dir/nats.log" >&2
        exit 1
    fi
    sleep 1
done

cd "$lab"
if ! go run -mod=readonly . "$ports_file"; then
    cat "$run_dir/nats.log" >&2
    exit 1
fi
