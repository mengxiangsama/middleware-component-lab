FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS build
RUN apk add --no-cache build-base ca-certificates curl libevent-dev openssl-dev pkgconf
WORKDIR /build
RUN curl -fsSL --retry 3 https://www.pgbouncer.org/downloads/files/1.26.1/pgbouncer-1.26.1.tar.gz -o pgbouncer.tar.gz \
    && echo '00886a2994b4844cd37110970df777772cfc42a74c400522c82fba509a3f42d9  pgbouncer.tar.gz' | sha256sum -c - \
    && tar -xzf pgbouncer.tar.gz --strip-components=1 \
    && ./configure --without-cares \
    && make -j2 pgbouncer

FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
RUN apk add --no-cache libevent libssl3 libcrypto3
COPY --from=build /build/pgbouncer /usr/local/bin/pgbouncer
COPY pgbouncer.ini users.txt /etc/pgbouncer/
USER 65534:65534
ENTRYPOINT ["pgbouncer", "/etc/pgbouncer/pgbouncer.ini"]
