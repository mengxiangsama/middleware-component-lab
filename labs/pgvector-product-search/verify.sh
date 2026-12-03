#!/bin/sh
set -eu

lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
image=pgvector/pgvector:0.8.7-pg19-trixie@sha256:ace863afa68a13560603dc7366fad0adb4f5ddd0a21c8f06418195f32e03fa08
instance="mcl-pgvector-search-$(openssl rand -hex 8)"
cleanup() {
    docker container rm --force --volumes "$instance" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

docker run --detach --name "$instance" --network none --tmpfs /var/lib/postgresql \
    --env POSTGRES_USER=vectorlab --env POSTGRES_DB=vectorlab \
    --env POSTGRES_HOST_AUTH_METHOD=trust "$image" >/dev/null

attempt=0
until docker exec "$instance" pg_isready -h 127.0.0.1 -U vectorlab -d vectorlab >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ] || [ "$(docker inspect -f '{{.State.Running}}' "$instance")" = false ]; then
        docker logs "$instance" >&2
        exit 1
    fi
    sleep 1
done

psql_lab() {
    docker exec -i "$instance" psql -X -qAt -v ON_ERROR_STOP=1 -U vectorlab -d vectorlab "$@"
}

search() {
    psql_lab -v "source_sku=$1" -v "shop_id=$2" -v "warehouse_id=$3" -v "top_k=$4" < "$lab/search.sql"
}

expect() {
    if [ "$1" != "$2" ]; then
        printf '%s\nExpected:\n%s\nReceived:\n%s\n' "$3" "$2" "$1" >&2
        exit 1
    fi
}

psql_lab < "$lab/setup.sql"
psql_lab <<'SQL'
SELECT 'PostgreSQL ' || current_setting('server_version') || ', pgvector ' || extversion
FROM pg_extension WHERE extname = 'vector';
SQL

nearest_without_filters=$(psql_lab <<'SQL'
SELECT string_agg(sku, ', ' ORDER BY sku)
FROM catalog_product
WHERE sku <> 'sku-seed' AND (embedding <=> '[1,0,0]'::vector) = 0;
SQL
)
expect "$nearest_without_filters" 'sku-inactive, sku-other-shop, sku-other-warehouse' \
    'The fixture should include three closer but ineligible products.'
printf 'Distance zero without eligibility filters: %s\n' "$nearest_without_filters"

actual=$(search sku-seed shop-a east 3)
expect "$actual" 'sku-a|Travel tripod|0.200000
sku-b|Travel support|0.200000
sku-c|Desk camera stand|0.400000' 'Unexpected filtered Top 3.'
printf 'Filtered Top 3 (SKU|title|cosine distance):\n%s\n' "$actual"

expect "$(search sku-seed shop-a east 1)" 'sku-a|Travel tripod|0.200000' 'Unexpected top row for tied distance.'
expect "$(search sku-seed shop-a west 3)" '' 'Source from the other warehouse should be unavailable.'
expect "$(search sku-seed shop-b east 3)" '' 'Source from the other shop should be unavailable.'
expect "$(search sku-inactive shop-a east 3)" '' 'Inactive source should be unavailable.'
printf 'Top 1 broke the tie by SKU. Other warehouse, other shop and inactive source returned no rows.\n'
