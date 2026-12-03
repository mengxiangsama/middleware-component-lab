#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
broker="mcl-rabbitmq-shipment-acl-$(openssl rand -hex 8)"
RABBITMQ_TOPOLOGY_PASSWORD=$(openssl rand -hex 24)
RABBITMQ_PUBLISHER_PASSWORD=$(openssl rand -hex 24)
RABBITMQ_WORKER_PASSWORD=$(openssl rand -hex 24)
export RABBITMQ_TOPOLOGY_PASSWORD RABBITMQ_PUBLISHER_PASSWORD RABBITMQ_WORKER_PASSWORD
image=rabbitmq:4.4.1-alpine@sha256:f25fbfbdb2754040e334ec6d6290a72d789027fadf7ee1702fadc7695cc90c77

cleanup() {
    docker rm -fv "$broker" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

docker run --detach --name "$broker" --publish 127.0.0.1::5672 \
    --env RABBITMQ_DEFAULT_VHOST=shipping_lab \
    --env RABBITMQ_DEFAULT_USER=topology_lab \
    --env "RABBITMQ_DEFAULT_PASS=$RABBITMQ_TOPOLOGY_PASSWORD" "$image" >/dev/null

attempt=0
until docker exec --user rabbitmq "$broker" rabbitmq-diagnostics -q -t 2 check_port_connectivity >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
        echo "The lab broker did not open its AMQP port." >&2
        exit 1
    fi
    sleep 1
done

ctl() {
    docker exec --user rabbitmq "$broker" rabbitmqctl -q -t 15 "$@"
}
ctl add_user orders_publisher "$RABBITMQ_PUBLISHER_PASSWORD"
ctl add_user shipment_worker "$RABBITMQ_WORKER_PASSWORD"
ctl add_vhost inventory_lab
ctl set_permissions -p shipping_lab orders_publisher '^$' '^shipment[.]events$' '^$'
ctl set_permissions -p shipping_lab shipment_worker '^$' '^$' '^shipment[.]ready$'
ctl list_permissions -p shipping_lab

binding=$(docker port "$broker" 5672/tcp)
case "$binding" in
    127.0.0.1:*) RABBITMQ_LAB_PORT=${binding##*:} ;;
    *) echo "Expected a loopback port, got: $binding" >&2; exit 1 ;;
esac
export RABBITMQ_LAB_PORT

cd "$root"
./mvnw -B -ntp -f labs/rabbitmq-shipment-permissions/pom.xml clean test
