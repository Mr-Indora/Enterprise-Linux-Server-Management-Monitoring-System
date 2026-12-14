"""Safe online SQLite backup and non-overwriting archive restore helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

_MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024
_MAX_METADATA_BYTES = 64 * 1024
_DATABASE_MEMBER = "monitoring.sqlite3"
_METADATA_MEMBER = "metadata.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _temporary_file(parent: Path, prefix: str) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=prefix, dir=parent)
    os.close(descriptor)
    path = Path(name)
    os.chmod(path, 0o600)
    return path


def _publish_no_replace(temporary: Path, target: Path) -> None:
    # A same-directory hard-link publishes the completed file atomically and fails
    # if another process created the target after our initial check.
    os.link(temporary, target)
    os.chmod(target, 0o600)
    temporary.unlink()


def create_sqlite_backup(source: str | Path, destination: str | Path) -> dict[str, object]:
    """Create a consistent SQLite online backup inside a checksummed ZIP archive.

    The target must not exist. The source database remains open to normal SQLite
    readers/writers; sqlite3.Connection.backup() captures a consistent snapshot.
    """
    source_path = Path(source)
    target = Path(destination)
    if str(source) == ":memory:":
        raise ValueError("in-memory SQLite databases cannot be backed up by path")
    if not source_path.is_file() or source_path.is_symlink():
        raise FileNotFoundError("source database must be an existing regular file")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"backup destination already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"backup destination directory does not exist: {target.parent}")
    if source_path.resolve() == target.resolve():
        raise ValueError("backup destination must differ from the source database")

    db_temp = _temporary_file(target.parent, ".elsm-db-")
    archive_temp = _temporary_file(target.parent, ".elsm-archive-")
    try:
        source_db = sqlite3.connect(str(source_path), timeout=5)
        backup_db = sqlite3.connect(str(db_temp), timeout=5)
        try:
            source_db.execute("PRAGMA busy_timeout=5000")
            source_db.backup(backup_db, pages=256, sleep=0.05)
            integrity = backup_db.execute("PRAGMA integrity_check").fetchone()[0]
            schema_version = int(backup_db.execute("PRAGMA user_version").fetchone()[0])
            if integrity != "ok":
                raise sqlite3.DatabaseError(f"backup integrity check failed: {integrity}")
        finally:
            backup_db.close()
            source_db.close()

        size = db_temp.stat().st_size
        if size > _MAX_BACKUP_BYTES:
            raise ValueError("database exceeds the configured backup archive size limit")
        metadata: dict[str, object] = {
            "format_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_name": source_path.name,
            "database_bytes": size,
            "database_sha256": _sha256(db_temp),
            "schema_version": schema_version,
            "integrity_check": integrity,
        }
        with zipfile.ZipFile(archive_temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(db_temp, _DATABASE_MEMBER)
            archive.writestr(_METADATA_MEMBER, json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        with zipfile.ZipFile(archive_temp, "r") as archive:
            if archive.testzip() is not None:
                raise zipfile.BadZipFile("backup archive failed CRC verification")
        with archive_temp.open("r+b") as handle:
            os.fsync(handle.fileno())
        _publish_no_replace(archive_temp, target)
        metadata["archive_bytes"] = target.stat().st_size
        metadata["compression_ratio"] = (target.stat().st_size / size) if size else 1.0
        metadata["archive_sha256"] = _sha256(target)
        return metadata
    finally:
        for temporary in (db_temp, archive_temp):
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass


def restore_sqlite_backup(archive_path: str | Path, destination: str | Path) -> dict[str, object]:
    """Verify and restore an archive to a new path without replacing existing data."""
    archive_path = Path(archive_path)
    target = Path(destination)
    if archive_path.is_symlink() or not archive_path.is_file():
        raise FileNotFoundError("backup archive must be an existing regular file")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"restore target already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"restore target directory does not exist: {target.parent}")
    if archive_path.resolve() == target.resolve():
        raise ValueError("restore target must differ from the archive")

    db_temp = _temporary_file(target.parent, ".elsm-restore-")
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            members = archive.infolist()
            names = [member.filename for member in members]
            if len(names) != 2 or set(names) != {_DATABASE_MEMBER, _METADATA_MEMBER}:
                raise zipfile.BadZipFile("archive must contain only the database and metadata members")
            if any(member.file_size > _MAX_BACKUP_BYTES for member in members):
                raise ValueError("backup archive member exceeds the configured size limit")
            info = archive.getinfo(_DATABASE_MEMBER)
            if info.file_size > _MAX_BACKUP_BYTES:
                raise ValueError("database member exceeds the configured size limit")
            metadata_bytes = archive.read(_METADATA_MEMBER)
            if len(metadata_bytes) > _MAX_METADATA_BYTES:
                raise ValueError("backup metadata exceeds the configured size limit")
            metadata = json.loads(metadata_bytes.decode("utf-8"))
            if not isinstance(metadata, dict) or metadata.get("format_version") != 1:
                raise ValueError("unsupported backup metadata format")
            copied = 0
            with archive.open(_DATABASE_MEMBER, "r") as source, db_temp.open("wb") as output:
                while True:
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    copied += len(block)
                    if copied > _MAX_BACKUP_BYTES:
                        raise ValueError("decompressed database exceeds the configured size limit")
                    output.write(block)
                output.flush()
                os.fsync(output.fileno())
        if copied != metadata.get("database_bytes") or _sha256(db_temp) != metadata.get("database_sha256"):
            raise ValueError("backup database checksum or size does not match metadata")
        connection = sqlite3.connect(str(db_temp), timeout=5)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if integrity != "ok":
                raise sqlite3.DatabaseError(f"restored database integrity check failed: {integrity}")
            if version > 1:
                raise ValueError(f"database schema {version} is newer than this ELSM version")
        finally:
            connection.close()
        _publish_no_replace(db_temp, target)
        return {
            "status": "verified",
            "restored_to": str(target),
            "database_bytes": copied,
            "database_sha256": _sha256(target),
            "integrity_check": integrity,
            "schema_version": version,
            "source_archive_sha256": _sha256(archive_path),
        }
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError):
        raise
    finally:
        try:
            db_temp.unlink()
        except FileNotFoundError:
            pass
