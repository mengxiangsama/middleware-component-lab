#!/bin/sh

set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
image='mysql:8.4.13@sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00'
DRUID_LAB_PASSWORD=$(openssl rand -hex 16)
export DRUID_LAB_PASSWORD
db=$(docker run --detach --publish 127.0.0.1::3306 \
    --env MYSQL_RANDOM_ROOT_PASSWORD=yes \
    --env MYSQL_DATABASE=warehouse \
    --env MYSQL_USER=shipment_lab \
    --env "MYSQL_PASSWORD=$DRUID_LAB_PASSWORD" \
    "$image")
trap 'docker rm -fv "$db" >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

attempt=0
until docker exec --env "MYSQL_PWD=$DRUID_LAB_PASSWORD" "$db" \
    mysql --protocol=TCP --host=127.0.0.1 --connect-timeout=2 \
    --user=shipment_lab --database=warehouse --execute='SELECT 1' >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 45 ]; then
        echo 'The lab database did not accept the fixture account.' >&2
        exit 1
    fi
    sleep 1
done

binding=$(docker port "$db" 3306/tcp)
case "$binding" in
    127.0.0.1:*) DRUID_LAB_PORT=${binding##*:} ;;
    *) echo "Expected a loopback MySQL port, got: $binding" >&2; exit 1 ;;
esac
export DRUID_LAB_PORT

cd "$root"
./mvnw -B -ntp -f labs/druid-mysql-stat/pom.xml clean test
