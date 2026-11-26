# FIFOA Labs MariaDB images

Builds MariaDB 10.11.19, 11.8.9 and 12.3.3 for linux/amd64 and linux/arm64 from the official indexes pinned in versions.json. The image inherits the upstream entrypoint and includes the familiar database maintenance commands.

## PhotoPrism adoption

After validating and publishing 12.3.3, change the MariaDB service image from huydbui/mariadb:12.3.3 to ghcr.io/fifoa-labs/mariadb:12.3.3. Preserve the environment, server arguments and both mounts. From the deployment directory, run:

    docker compose pull mariadb
    docker compose up -d --no-deps mariadb

Verify the PhotoPrism library is accessible and run a managed backup. Retain the original image digest and pre-switch backup for recovery.

## Backup and recovery

Plain backup and backup --modern produce a compressed SQL archive and a checksum manifest in /backups. Keep both original filenames. Use backup --legacy for historical single-file output. List archives with backups --json. On a disposable recovery target, run:

    restore ARCHIVE.sql.gz --yes --confirm-db EXACT_DATABASE

For a trusted unmanifested historical archive, also pass --legacy --legacy-confirm-db EXACT_DATABASE. Restore replaces the selected database. Retention previews with remove-old-backups --keep 5 and applies with --yes.

## Development and release

Run make check and make pre-push on a feature branch. For each supported major, run the following targets on AMD64 and ARM64:

    make build-mariadb-12
    make test-mariadb-12
    make test-mariadb-interop-12
    make scan-mariadb-12

Integration exercises stored objects, recovery and corrupt archives. The interop test creates disposable volumes, writes through the application user on the personal image, replaces the container with the candidate and checks the same data and credentials. It also restores historical and managed archives onto fresh storage.

After release approval, make publish-mariadb-12 publishes the patch, minor, major and latest tags from synchronized main. Verify the published multi-platform digest and both child images before switching consumers.
