#!/bin/sh
set -eu

lab_dir=$(cd -- "$(dirname -- "$0")" && pwd)
prometheus_image=prom/prometheus:v3.16.0

promtool() {
    if [ -n "${PROMTOOL:-}" ]; then
        (cd "$lab_dir" && command "$PROMTOOL" "$@")
        return
    fi
    docker run --rm --network none --entrypoint /bin/promtool \
        --mount "type=bind,src=$lab_dir,dst=/lab,readonly" \
        --workdir /lab "$prometheus_image" "$@"
}

promtool --version
promtool check rules alerts.yml coverage.yml roster.yml roster-snapshot.yml roster-environment.yml roster-authority.yml roster-cluster.yml
promtool test rules alerts.test.yml coverage.test.yml roster.test.yml roster-snapshot.test.yml roster-environment.test.yml roster-authority.test.yml roster-cluster.test.yml
