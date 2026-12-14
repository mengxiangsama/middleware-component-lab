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

container=
cleanup() {
    if [ -n "$container" ]; then
        docker rm -fv "$container" >/dev/null || {
            echo "Inspect lab container $container before retrying cleanup." >&2
            exit 1
        }
        printf 'Removed lab container %s\n' "$container"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

# Optionally use the upstream tarball and an already local JRE instead of pulling an image.
archive=${NACOS_LAB_ARCHIVE:-}
if [ -n "$archive" ]; then
    expected=e6fb1012f4ccc5822837fbdf3b9ccf295b9a947f092744b8f45158cb40c7762b
    actual=$(openssl dgst -sha256 < "$archive" | awk '{print $NF}')
    [ "$actual" = "$expected" ] || { echo "Unexpected Nacos 3.3.1 archive digest." >&2; exit 1; }
    set -- --pull=never --entrypoint /bin/sh eclipse-temurin:17-jre -ec '
        cd /nacos
        printf "\nnacos.core.auth.enabled=false\nnacos.core.auth.admin.enabled=false\nnacos.core.auth.console.enabled=false\n" >> conf/application.properties
        printf "nacos.plugin.auth.nacos.token.secret.key=%s\nnacos.core.auth.server.identity.key=%s\nnacos.core.auth.server.identity.value=%s\n" \
            "$NACOS_AUTH_TOKEN" "$NACOS_AUTH_IDENTITY_KEY" "$NACOS_AUTH_IDENTITY_VALUE" >> conf/application.properties
        exec java -Xms256m -Xmx512m -Dnacos.standalone=true -Dnacos.deployment.type=merged -Dnacos.home=/nacos \
            -Dloader.path=/nacos/plugins,/nacos/plugins/health,/nacos/plugins/cmdb,/nacos/plugins/selector \
            -jar target/nacos-server.jar --spring.config.additional-location=file:/nacos/conf/
    '
else
    set -- "$image"
fi

# Only local clients can reach this disposable standalone server.
NACOS_AUTH_TOKEN=$(openssl rand -base64 32)
NACOS_AUTH_IDENTITY_KEY="lab-$(openssl rand -hex 8)"
NACOS_AUTH_IDENTITY_VALUE=$(openssl rand -hex 16)
export NACOS_AUTH_TOKEN NACOS_AUTH_IDENTITY_KEY NACOS_AUTH_IDENTITY_VALUE
container=$(docker create --name "$instance" \
    --publish "127.0.0.1:$http_port:8848" --publish "127.0.0.1:$grpc_port:9848" \
    --env MODE=standalone --env NACOS_AUTH_ENABLE=false \
    --env NACOS_AUTH_ADMIN_ENABLE=false --env NACOS_AUTH_CONSOLE_ENABLE=false \
    --env NACOS_AUTH_TOKEN --env NACOS_AUTH_IDENTITY_KEY --env NACOS_AUTH_IDENTITY_VALUE \
    --env JVM_XMS=256m --env JVM_XMX=512m --env JVM_XMN=128m "$@")
unset NACOS_AUTH_TOKEN NACOS_AUTH_IDENTITY_KEY NACOS_AUTH_IDENTITY_VALUE
printf 'Created lab container %s %s\n' "$instance" "$container"
if [ -n "$archive" ]; then
    gzip -dc < "$archive" | docker cp - "$container":/
fi
docker start "$container" >/dev/null

is_ready() {
    curl --noproxy '*' -fsS --max-time 2 \
        "http://127.0.0.1:$http_port/nacos/v3/admin/core/state/readiness" 2>/dev/null |
        grep -Eq '"data"[[:space:]]*:[[:space:]]*"ok"'
}

attempt=0
until is_ready; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ] || [ "$(docker inspect -f '{{.State.Running}}' "$container")" = false ]; then
        echo "Nacos readiness did not return ok." >&2
        echo "Inspect the local server startup configuration and resources." >&2
        exit 1
    fi
    sleep 1
done

if ! curl --noproxy '*' -fsS --max-time 5 "http://127.0.0.1:$http_port/nacos/v3/admin/core/state" |
        grep -Eq '"version"[[:space:]]*:[[:space:]]*"3\.3\.1"'; then
    echo "Unexpected Nacos server version." >&2
    exit 1
fi
echo "Nacos server state: ready, version 3.3.1"

cd "$root"
./mvnw -B -ntp -f labs/nacos-order-config/pom.xml clean test "-Dnacos.lab.server=127.0.0.1:$http_port"
