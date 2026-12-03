#!/bin/sh
set -eu

lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
image=cassandra:5.0.9-trixie@sha256:2f273c245a9252da83fae68a926036c4ed7988c69a847c7b6e73e8f802eada31
instance="mcl-cassandra-lwt-$(openssl rand -hex 8)"
cleanup() {
    docker container rm --force --volumes "$instance" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

docker run --detach --name "$instance" --hostname localhost --network none --tmpfs /var/lib/cassandra \
    --env CASSANDRA_LISTEN_ADDRESS=127.0.0.1 --env CASSANDRA_RPC_ADDRESS=127.0.0.1 \
    --env CASSANDRA_BROADCAST_ADDRESS=127.0.0.1 --env CASSANDRA_BROADCAST_RPC_ADDRESS=127.0.0.1 \
    --env CASSANDRA_SEEDS=127.0.0.1 --env CASSANDRA_DC=datacenter1 \
    --env MAX_HEAP_SIZE=768M "$image" >/dev/null

attempt=0
until docker exec "$instance" cqlsh --no-color --connect-timeout=2 --request-timeout=3 \
    -e 'SELECT release_version FROM system.local;' 127.0.0.1 9042 >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 45 ] || [ "$(docker inspect -f '{{.State.Running}}' "$instance")" = false ]; then
        docker logs --tail 80 "$instance" >&2
        exit 1
    fi
    sleep 2
done

docker exec -i "$instance" python3 -B - < "$lab/verify.py"
