#!/usr/bin/env python3
"""Safe, standard-library maintenance for legacy MySQL and MariaDB images.

Managed archives are complete only when their companion manifest exists.
Historical .sql.gz dumps require a separate, explicit legacy restore opt-in.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile


class MaintenanceError(Exception):
    """An expected error which must never be reported as success."""


def fail(message: str) -> None:
    raise MaintenanceError(message)


def required_database(engine: str) -> str:
    database = os.getenv(f"{engine.upper()}_DATABASE", "")
    if not database or "\x00" in database or len(database.encode()) > 64 or any(
        c in database for c in "\n\r"
    ):
        fail(f"Set a valid {engine.upper()}_DATABASE (1-64 UTF-8 bytes).")
    return database


def quote_identifier(name: str) -> str:
    if not name or "\x00" in name or len(name.encode()) > 64:
        fail("Invalid SQL identifier.")
    return "`" + name.replace("`", "``") + "`"


def quote_literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def configuration(engine: str) -> tuple[str, str, str, str]:
    env = engine.upper()
    user = os.getenv(f"{env}_USER") or "root"
    password = os.getenv(f"{env}_PASSWORD")
    if password is None:
        password = os.getenv(f"{env}_ROOT_PASSWORD", "")
    if not password or any(c in password for c in "\n\r\x00"):
        fail(f"Set {env}_PASSWORD or {env}_ROOT_PASSWORD (without newlines).")
    host = os.getenv(f"{env}_HOST", "127.0.0.1")
    port = os.getenv(f"{env}_PORT", "3306")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        fail("Invalid port.")
    if host.startswith("-") or any(c in host for c in "\n\r\x00"):
        fail("Invalid host.")
    return user, password, host, port


@contextlib.contextmanager
def client_options(engine: str):
    user, password, host, port = configuration(engine)
    # No credentials on the command line, in logs or in the archive manifest.
    with tempfile.TemporaryDirectory(prefix="db-maint-auth-") as folder:
        options = Path(folder) / "client.cnf"
        def encode(value: str) -> str:
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
        options.write_text(
            "[client]\n"
            f"user={encode(user)}\npassword={encode(password)}\n"
            f"host={encode(host)}\nport={port}\n",
            encoding="utf-8",
        )
        options.chmod(0o600)
        yield f"--defaults-extra-file={options}"


def binary(engine: str, dump: bool) -> str:
    return ("mysqldump" if dump else "mysql") if engine == "mysql" else (
        "mariadb-dump" if dump else "mariadb"
    )


def client(engine: str, options: str, *, dump: bool = False) -> list[str]:
    return [binary(engine, dump), options, "--protocol=TCP", "--default-character-set=utf8mb4"]


def query(engine: str, options: str, sql: str) -> str:
    cmd = client(engine, options) + ["--batch", "--skip-column-names", "--execute", sql]
    result = subprocess.run(cmd, text=True, capture_output=True, check=False)
    if result.returncode:
        fail(f"{engine} query failed: {result.stderr.strip()[:500]}")
    return result.stdout.strip()


def version(engine: str, options: str) -> tuple[str, str]:
    full = query(engine, options, "SELECT VERSION()")
    match = re.match(r"^(\d+)", full)
    if match is None:
        fail("Cannot identify server version.")
    return full, match.group(1)


def storage() -> tuple[Path, str]:
    raw = os.getenv("BACKUP_DIR", os.getenv("BACKUP_DIR_PATH", "/backups"))
    folder = Path(raw)
    prefix = os.getenv("BACKUP_FILE_PREFIX", "backup")
    if not folder.is_absolute() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", prefix):
        fail("BACKUP_DIR must be absolute and BACKUP_FILE_PREFIX must be safe.")
    if folder.is_symlink():
        fail("Backup directory may not be a symlink.")
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve(strict=True)
    if folder == Path("/var/lib/mysql") or Path("/var/lib/mysql") in folder.parents:
        fail("Backup directory must not be inside the database data directory.")
    return folder, prefix


@contextlib.contextmanager
def locked(folder: Path):
    lockfile = folder / ".database-maintenance.lock"
    if lockfile.is_symlink():
        fail("Unsafe lock file.")
    fd = os.open(lockfile, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def safe_regular(path: Path) -> bool:
    try:
        item = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISREG(item.st_mode) and not path.is_symlink()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_gzip(path: Path) -> None:
    if not safe_regular(path):
        fail(f"Archive is not a regular file: {path.name}")
    try:
        with gzip.open(path, "rb") as source:
            while source.read(1048576):
                pass
    except (OSError, EOFError) as exc:
        fail(f"Archive failed gzip validation: {exc}")


def sync_directory(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_exclusive(source: Path, target: Path) -> None:
    # Hard-link creation refuses overwriting an existing archive or manifest.
    os.link(source, target, follow_symlinks=False)
    source.unlink()
    sync_directory(target.parent)


def backup(engine: str, modern: bool) -> None:
    database = required_database(engine)
    folder, prefix = storage()
    with locked(folder), client_options(engine) as options:
        server_version, major = version(engine, options)
        now = dt.datetime.now(dt.timezone.utc)
        if modern:
            identity = hashlib.sha256(database.encode()).hexdigest()[:12]
            name = (
                f"{prefix}_{identity}_{now:%Y%m%dT%H%M%S%fZ}_"
                f"{secrets.token_hex(4)}.sql.gz"
            )
        else:
            name = f"{prefix}_{now:%Y_%m_%dT%H_%M_%S_%f}.sql.gz"
        target = folder / name
        manifest_path = folder / (name + ".json")
        if target.exists() or target.is_symlink() or manifest_path.exists():
            fail("Backup filename already exists.")
        command = client(engine, options, dump=True) + [
            "--single-transaction", "--quick", "--routines", "--events",
            "--triggers", "--hex-blob", "--no-tablespaces",
        ]
        if engine == "mysql":
            command.append("--set-gtid-purged=OFF")
        command += ["--databases", database]
        fd, temporary_name = tempfile.mkstemp(prefix=".backup-", suffix=".tmp", dir=folder)
        temporary = Path(temporary_name)
        os.fchmod(fd, 0o600)
        try:
            with os.fdopen(fd, "wb") as destination:
                with gzip.GzipFile(filename="", fileobj=destination, mode="wb") as compressed:
                    proc = subprocess.Popen(command, stdout=subprocess.PIPE)
                    assert proc.stdout is not None
                    for chunk in iter(lambda: proc.stdout.read(1048576), b""):
                        compressed.write(chunk)
                    proc.stdout.close()
                    if proc.wait() != 0:
                        fail("Database dump command failed; no archive published.")
                destination.flush()
                os.fsync(destination.fileno())
            inspect_gzip(temporary)
            if temporary.stat().st_size == 0:
                fail("Empty backup.")
            if modern:
                details = {
                    "format": "fifoa-legacy-managed-v1", "engine": engine,
                    "database": database, "server_version": server_version,
                    "major": major, "archive": name,
                    "created_utc": now.isoformat(),
                    "size": temporary.stat().st_size,
                    "sha256": sha256(temporary),
                }
                meta_fd, meta_name = tempfile.mkstemp(prefix=".manifest-", dir=folder)
                metadata = Path(meta_name)
                try:
                    with os.fdopen(meta_fd, "w", encoding="utf-8") as stream:
                        json.dump(details, stream, sort_keys=True, indent=2)
                        stream.write("\n")
                        stream.flush()
                        os.fsync(stream.fileno())
                    publish_exclusive(temporary, target)
                    publish_exclusive(metadata, manifest_path)
                finally:
                    metadata.unlink(missing_ok=True)
            else:
                publish_exclusive(temporary, target)
            print(name)
        finally:
            temporary.unlink(missing_ok=True)


def managed_manifest(path: Path, engine: str, database: str) -> dict:
    meta = Path(str(path) + ".json")
    if not safe_regular(meta):
        fail("Missing or unsafe managed archive manifest.")
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"Malformed manifest: {exc}")
    if (
        data.get("format") != "fifoa-legacy-managed-v1"
        or data.get("engine") != engine
        or data.get("database") != database
        or data.get("archive") != path.name
        or not isinstance(data.get("size"), int)
        or data["size"] != path.stat().st_size
        or not isinstance(data.get("sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
        or not isinstance(data.get("major"), str)
    ):
        fail("Manifest identity, size or format does not match the selected database.")
    if sha256(path) != data["sha256"]:
        fail("Archive checksum mismatch.")
    return data


def restore(engine: str, filename: str, *, yes: bool, confirm_db: str | None,
            legacy: bool, legacy_confirm_db: str | None) -> None:
    database = required_database(engine)
    folder, prefix = storage()
    if (
        filename != Path(filename).name or filename in {".", ".."}
        or not filename.startswith(prefix + "_") or not filename.endswith(".sql.gz")
    ):
        fail("Restore accepts only a safe backup filename, not a path.")
    archive = folder / filename
    if not safe_regular(archive):
        fail("Backup is missing, a symlink, or not a regular file.")
    with locked(folder), client_options(engine) as options:
        manifest_file = Path(str(archive) + ".json")
        if manifest_file.exists() or manifest_file.is_symlink():
            details = managed_manifest(archive, engine, database)
            if legacy:
                fail("--legacy cannot be used with managed archives.")
            _, dest_major = version(engine, options)
            if details["major"] != dest_major:
                fail("Cross-major restore requires separate reviewed migration procedures.")
        else:
            if not legacy or legacy_confirm_db != database:
                fail(
                    "Unmanifested historical dump: use --legacy "
                    "--legacy-confirm-db EXACT_DATABASE after independent verification."
                )
            print("WARNING: Legacy dump has no verifiable source database identity.", file=sys.stderr)
        inspect_gzip(archive)  # Complete decode before any destructive command.
        if yes:
            if confirm_db != database:
                fail("Noninteractive restore requires --confirm-db EXACT_DATABASE.")
        elif input(f"Type {database!r} to authorize destructive restore: ").strip() != database:
            fail("Restore declined (database confirmation mismatch).")
        # Avoid interpolating an unescaped identifier from the environment.
        identifier = quote_identifier(database)
        query(engine, options, f"DROP DATABASE IF EXISTS {identifier}")
        if legacy:
            query(engine, options, f"CREATE DATABASE {identifier}")
        importer = client(engine, options) + ["--binary-mode=1"]
        if legacy:
            importer.append(database)
        proc = subprocess.Popen(importer, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        try:
            with gzip.open(archive, "rb") as stream:
                for chunk in iter(lambda: stream.read(1048576), b""):
                    proc.stdin.write(chunk)
            proc.stdin.close()
        except (OSError, BrokenPipeError):
            proc.stdin.close()
            proc.wait()
            fail("Import stream failed; destination may be incomplete.")
        if proc.wait() != 0:
            fail("SQL import failed; destination may be incomplete.")
        present = query(
            engine, options,
            "SELECT COUNT(*) FROM information_schema.SCHEMATA "
            f"WHERE SCHEMA_NAME={quote_literal(database)}",
        )
        if present != "1":
            fail("Imported database missing; restore cannot be reported successful.")
        print(f"Restored {database} from {filename}")


def list_backups(engine: str, json_mode: bool) -> None:
    database = required_database(engine)
    folder, prefix = storage()
    rows = []
    for archive in folder.iterdir():
        if (
            not archive.name.startswith(prefix + "_")
            or not archive.name.endswith(".sql.gz") or not safe_regular(archive)
        ):
            continue
        manifest = Path(str(archive) + ".json")
        if safe_regular(manifest):
            try:
                item = json.loads(manifest.read_text(encoding="utf-8"))
                if (item.get("engine"), item.get("database"), item.get("archive")) != (
                    engine, database, archive.name
                ):
                    continue
            except (OSError, ValueError):
                continue
            kind = "managed"
        elif not manifest.exists() and not manifest.is_symlink():
            kind = "legacy-unverified"
        else:
            continue
        rows.append({"filename": archive.name, "kind": kind, "size": archive.stat().st_size})
    rows.sort(key=lambda row: row["filename"], reverse=True)
    if json_mode:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(f"{row['filename']}  {row['kind']}  {row['size']} bytes")


def retention(engine: str, keep: int, yes: bool) -> None:
    if keep < 1:
        fail("Retention must keep at least one completed managed backup.")
    database = required_database(engine)
    folder, prefix = storage()
    with locked(folder):
        archives = []
        for path in folder.iterdir():
            if not (
                path.name.startswith(prefix + "_") and path.name.endswith(".sql.gz")
                and safe_regular(path) and safe_regular(Path(str(path) + ".json"))
            ):
                continue
            try:
                managed_manifest(path, engine, database)
            except MaintenanceError:
                continue  # Never delete unknown, corrupt or incomplete archives.
            archives.append(path)
        archives.sort(key=lambda p: p.name, reverse=True)
        for path in archives[keep:]:
            print(("DELETE " if yes else "WOULD DELETE ") + path.name)
            if yes:
                path.unlink()
                Path(str(path) + ".json").unlink()
        if yes:
            sync_directory(folder)
        else:
            print("Dry-run only: add --yes to delete scoped, completed managed backups.")


def main(engine: str, action: str) -> int:
    parser = argparse.ArgumentParser(prog=action)
    if action == "backup":
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--modern", action="store_true")
        mode.add_argument("--legacy", action="store_true")
    elif action == "backups":
        parser.add_argument("--json", action="store_true")
    elif action == "restore":
        parser.add_argument("filename")
        parser.add_argument("-y", "--yes", action="store_true")
        parser.add_argument("--confirm-db")
        parser.add_argument("--legacy", action="store_true")
        parser.add_argument("--legacy-confirm-db")
    elif action == "remove-old-backups":
        parser.add_argument("keep_positional", nargs="?", type=int)
        parser.add_argument("--keep", type=int, default=None)
        parser.add_argument("--yes", action="store_true")
    else:
        fail("Unknown maintenance command.")
    args = parser.parse_args()
    try:
        if action == "backup":
            backup(engine, not args.legacy)
        elif action == "backups":
            list_backups(engine, args.json)
        elif action == "restore":
            restore(engine, args.filename, yes=args.yes, confirm_db=args.confirm_db,
                    legacy=args.legacy, legacy_confirm_db=args.legacy_confirm_db)
        else:
            keep = args.keep if args.keep is not None else (args.keep_positional if args.keep_positional is not None else int(os.getenv("BACKUP_KEEP_COUNT", "5")))
            retention(engine, keep, args.yes)
        return 0
    except (MaintenanceError, OSError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit("Import this module through one of the maintenance commands.")
