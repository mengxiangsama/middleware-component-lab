#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
image=apachepulsar/pulsar@sha256:4507075d8c11b34629f3a0b41f48e3c659951e601538562ee0c088cd2c737ec0
port=${PULSAR_LAB_PORT:-16651}
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/pulsar-shipment-dlt.XXXXXX")
broker=
cleanup() {
    if [ -n "$broker" ]; then
        docker stop --time 5 "$broker" >/dev/null 2>&1 || true
    fi
    find "$build_dir" -depth -delete
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

broker=$(docker run --rm --detach \
    --publish "127.0.0.1:$port:$port" \
    --env "PULSAR_PREFIX_brokerServicePort=$port" \
    --env 'PULSAR_MEM=-Xms256m -Xmx512m -XX:MaxDirectMemorySize=512m' \
    --entrypoint /bin/bash "$image" -c \
    'bin/apply-config-from-env.py conf/standalone.conf && exec bin/pulsar standalone --advertised-address 127.0.0.1 --no-functions-worker')

for attempt in $(seq 1 60); do
    if docker exec "$broker" curl -fsS --max-time 2 http://127.0.0.1:8080/admin/v2/brokers/health >/dev/null 2>&1; then
        export PULSAR_LAB_URL="pulsar://127.0.0.1:$port"
        cd "$root"
        ./mvnw -B -f labs/pulsar-shipment-dead-letter/pom.xml "-Dlab.buildDir=$build_dir" test
        exit
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$broker" 2>/dev/null)" != true ]; then
        break
    fi
    sleep 1
done

echo "The Pulsar standalone broker did not become healthy." >&2
docker logs --tail 60 "$broker" >&2 || true
exit 1
