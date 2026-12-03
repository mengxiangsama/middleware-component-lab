#!/bin/sh
set -eu

lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
etcd_bin=${ETCD_BIN:-etcd}
client_port=${ETCD_LAB_CLIENT_PORT:-32379}
peer_port=${ETCD_LAB_PEER_PORT:-32380}
for port in "$client_port" "$peer_port"; do
    case "$port" in
        0*|*[!0-9]*|??????*|'') echo 'Lab ports must be decimal integers between 1 and 65535.' >&2; exit 1 ;;
    esac
    if [ "$port" -gt 65535 ]; then
        echo 'Lab ports must be decimal integers between 1 and 65535.' >&2
        exit 1
    fi
done
if [ "$client_port" = "$peer_port" ]; then
    echo 'Choose different client and peer ports.' >&2
    exit 1
fi

"$etcd_bin" --version
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/mcl-etcd-watch.XXXXXX")
member=${run_dir##*/}
client="http://127.0.0.1:$client_port"
peer="http://127.0.0.1:$peer_port"
etcd_pid=
cleanup() {
    if [ -n "$etcd_pid" ]; then
        kill "$etcd_pid" 2>/dev/null || true
        wait "$etcd_pid" 2>/dev/null || true
    fi
    rm -rf "$run_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

"$etcd_bin" --name "$member" --data-dir "$run_dir/data" \
    --listen-client-urls "$client" --advertise-client-urls "$client" \
    --listen-peer-urls "$peer" --initial-advertise-peer-urls "$peer" \
    --initial-cluster "$member=$peer" --initial-cluster-token "$member" >"$run_dir/etcd.log" 2>&1 &
etcd_pid=$!

attempt=0
while ! kill -0 "$etcd_pid" 2>/dev/null ||
      ! curl --noproxy '*' -fsS --max-time 1 "$client/readyz" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ] || ! kill -0 "$etcd_pid" 2>/dev/null; then
        cat "$run_dir/etcd.log" >&2
        exit 1
    fi
    sleep 1
done

cd "$lab"
go run . "127.0.0.1:$client_port" "$member"
