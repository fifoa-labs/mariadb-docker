# Preserve the official mariadb entrypoint, data layout and initialization behavior.
ARG BASE_IMAGE=mariadb:12.3.3@sha256:4aaf88b3106382c8c18e49f0cec60267be618fc22f858c4503afb2a2555afed3
# Rebuild upstream gosu 1.19 with a patched Go standard library.
FROM --platform=$BUILDPLATFORM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS gosu_build
ARG TARGETARCH
RUN git init /src && git -C /src fetch --depth=1 https://github.com/tianon/gosu.git 6456aaa0f3c854d199d0f037f068eb97515b7513 \
    && git -C /src checkout --detach FETCH_HEAD
WORKDIR /src
RUN CGO_ENABLED=0 GOOS=linux GOARCH=$TARGETARCH go build -mod=readonly -trimpath -o /out/gosu .

FROM ${BASE_IMAGE}
ARG REVISION
ARG MARIADB_PATCH
LABEL org.opencontainers.image.source="https://github.com/fifoa-labs/mariadb-docker" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.version="$MARIADB_PATCH"
COPY --from=gosu_build /out/gosu /usr/local/bin/gosu
RUN test "$(gosu nobody id -u)" = "$(id -u nobody)"
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /backups
COPY mariadb/initdb/ /docker-entrypoint-initdb.d/
COPY mariadb/insights/ /usr/local/share/insights/
COPY mariadb/maintenance/ /usr/local/bin/maintenance/
RUN chmod 0755 /usr/local/bin/maintenance/backup \
    /usr/local/bin/maintenance/backups \
    /usr/local/bin/maintenance/restore \
    /usr/local/bin/maintenance/remove-old-backups \
    /usr/local/bin/maintenance/insights-grant-readonly \
    /usr/local/bin/maintenance/smoke-test \
    && mv /usr/local/bin/maintenance/* /usr/local/bin/ \
    && rmdir /usr/local/bin/maintenance
# Inherited entrypoint and default image user are intentionally unchanged.
