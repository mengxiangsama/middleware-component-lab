#!/bin/sh
set -eu

lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
image=mysql:8.4.13@sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00
container="mcl-mysql-callback-upsert-$(openssl rand -hex 8)"
password=$(openssl rand -hex 24)

cleanup() {
    docker rm -fv "$container" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

docker run -d --name "$container" --network none \
    --env MYSQL_RANDOM_ROOT_PASSWORD=yes --env MYSQL_DATABASE=shipment \
    --env MYSQL_USER=shipment_lab --env "MYSQL_PASSWORD=$password" \
    "$image" --skip-log-bin >/dev/null

mysql() {
    docker exec -i -e "MYSQL_PWD=$password" "$container" mysql \
        --protocol=TCP --get-server-public-key --connect-timeout=2 \
        --batch --raw --skip-column-names -h 127.0.0.1 -u shipment_lab -D shipment "$@"
}

attempt=0
until version=$(mysql -e 'SELECT VERSION()' </dev/null 2>/dev/null); do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 45 ]; then
        echo "The lab database did not become ready." >&2
        exit 1
    fi
    sleep 1
done
printf 'MySQL %s\n' "$version"

mysql < "$lab/schema.sql"
actual=$(mysql < "$lab/replay.sql")
expected=$(printf 'replace-101\tchanged\t1200\tUNREVIEWED\tDELETE:old,INSERT:new\t-\nupsert-101\tkept\t1200\tREVIEWED\tUPDATE:old\treceipt-upsert-101')
if [ "$actual" != "$expected" ]; then
    printf 'Unexpected replay output:\n%s\n' "$actual" >&2
    exit 1
fi
printf '%s\n' "$actual"
printf 'Verified freight, operator note, primary key, replay audit and child receipt.\n'
