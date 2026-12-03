#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
python=${PYTHON:-.venv/bin/python}
image='docker.io/library/postgres:19.0-alpine3.24@sha256:cac45fb483caee3668946088a1c0532db89d5285c28dbfeac889b4068296e06f'
password=$("$python" -B -c 'import secrets; print(secrets.token_hex(16))')

container=$(docker run --detach --rm \
  --label middleware-component-lab=psycopg-pipeline-shipment-batches \
  --publish 127.0.0.1::5432 \
  --tmpfs /var/lib/postgresql:rw,nosuid,nodev,size=128m \
  --env POSTGRES_DB=pipeline_lab \
  --env POSTGRES_USER=pipeline \
  --env POSTGRES_PASSWORD="$password" \
  "$image")
trap 'docker rm --force "$container" >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

for ((attempt = 0; attempt < 60; attempt++)); do
  if docker exec "$container" pg_isready --quiet --host=127.0.0.1 \
    --username=pipeline --dbname=pipeline_lab; then
    endpoint=$(docker port "$container" 5432/tcp)
    PIPELINE_PORT=${endpoint##*:} PIPELINE_PASSWORD="$password" PSYCOPG_IMPL=binary \
      "$python" -B -m unittest -v
    exit
  fi
  sleep 0.25
done

docker logs "$container" >&2
exit 1
