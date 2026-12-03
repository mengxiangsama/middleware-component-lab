#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
instance="mcl-nacos-order-$(openssl rand -hex 8)"
image=nacos/nacos-server:v3.3.1-slim@sha256:587d1d3cc006a90ea007548485473619c5bf33f590a471097c77861b9edc9621
http_port=${NACOS_LAB_HTTP_PORT:-28848}
case "$http_port" in
    0*|*[!0-9]*|??????*) echo "NACOS_LAB_HTTP_PORT must be a decimal port." >&2; exit 1 ;;
esac
if [ "$http_port" -lt 1 ] || [ "$http_port" -gt 64535 ]; then
    echo "NACOS_LAB_HTTP_PORT must be between 1 and 64535." >&2
    exit 1
fi
grpc_port=$((http_port + 1000))

cleanup() {
    docker rm -fv "$instance" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

# Only local clients can reach this disposable standalone server.
docker run --detach --name "$instance" \
    --publish "127.0.0.1:$http_port:8848" --publish "127.0.0.1:$grpc_port:9848" \
    --env MODE=standalone --env NACOS_AUTH_ENABLE=false \
    --env NACOS_AUTH_ADMIN_ENABLE=false --env NACOS_AUTH_CONSOLE_ENABLE=false \
    --env "NACOS_AUTH_TOKEN=$(openssl rand -base64 32)" \
    --env "NACOS_AUTH_IDENTITY_KEY=lab-$(openssl rand -hex 8)" \
    --env "NACOS_AUTH_IDENTITY_VALUE=$(openssl rand -hex 16)" \
    --env JVM_XMS=256m --env JVM_XMX=512m --env JVM_XMN=128m "$image" >/dev/null

is_ready() {
    curl --noproxy '*' -fsS --max-time 2 \
        "http://127.0.0.1:$http_port/nacos/v3/admin/core/state/readiness" 2>/dev/null |
        grep -Eq '"data"[[:space:]]*:[[:space:]]*"ok"'
}

attempt=0
until is_ready; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ] || [ "$(docker inspect -f '{{.State.Running}}' "$instance")" = false ]; then
        echo "Nacos readiness did not return ok." >&2
        docker logs --tail 50 "$instance" >&2
        exit 1
    fi
    sleep 1
done

printf 'Nacos server state: '
curl --noproxy '*' -fsS --max-time 5 "http://127.0.0.1:$http_port/nacos/v3/admin/core/state"
printf '\n'

cd "$root"
./mvnw -B -ntp -f labs/nacos-order-config/pom.xml clean test "-Dnacos.lab.server=127.0.0.1:$http_port"
