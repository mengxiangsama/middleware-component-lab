#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
image=rabbitmq:4.4.1-alpine@sha256:f25fbfbdb2754040e334ec6d6290a72d789027fadf7ee1702fadc7695cc90c77
RABBITMQ_PREFETCH_BROKER="mcl-rabbitmq-prefetch-$(openssl rand -hex 8)"
RABBITMQ_PREFETCH_PASSWORD=$(openssl rand -hex 24)
export RABBITMQ_PREFETCH_BROKER RABBITMQ_PREFETCH_PASSWORD

cleanup() {
    docker container rm --force --volumes "$RABBITMQ_PREFETCH_BROKER" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

docker run --detach --name "$RABBITMQ_PREFETCH_BROKER" --publish 127.0.0.1::5672 \
    --env RABBITMQ_DEFAULT_VHOST=prefetch_lab --env RABBITMQ_DEFAULT_USER=prefetch_lab \
    --env "RABBITMQ_DEFAULT_PASS=$RABBITMQ_PREFETCH_PASSWORD" "$image" >/dev/null

attempt=0
until docker exec --user rabbitmq "$RABBITMQ_PREFETCH_BROKER" \
    rabbitmq-diagnostics -q -t 2 check_port_connectivity >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ] || [ "$(docker inspect -f '{{.State.Running}}' "$RABBITMQ_PREFETCH_BROKER")" = false ]; then
        docker logs --tail 50 "$RABBITMQ_PREFETCH_BROKER" >&2
        exit 1
    fi
    sleep 1
done

binding=$(docker port "$RABBITMQ_PREFETCH_BROKER" 5672/tcp)
case "$binding" in
    127.0.0.1:*) RABBITMQ_PREFETCH_PORT=${binding##*:} ;;
    *) echo "Expected a loopback port, got: $binding" >&2; exit 1 ;;
esac
export RABBITMQ_PREFETCH_PORT

cd "$root"
./mvnw -B -ntp -f labs/rabbitmq-worker-prefetch/pom.xml clean test
