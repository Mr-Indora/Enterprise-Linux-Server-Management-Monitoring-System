"""Safe online SQLite backup and non-overwriting archive restore helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import zipfile

_MAX_BACKUP_BYTES = 2 * 1024 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
_MAX_METADATA_BYTES = 64 * 1024
_MAX_BACKUP_SECONDS = 60.0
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
    path = Path(name)
    try:
        os.close(descriptor)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        raise
    return path


def _publish_no_replace(temporary: Path, target: Path) -> None:
    # A same-directory hard-link publishes the completed file atomically and fails
    # if another process created the target after our initial check.
    os.link(temporary, target)
    try:
        os.chmod(target, 0o600)
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    temporary.unlink()


def _remove_temporary(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def create_sqlite_backup(source: str | Path, destination: str | Path) -> dict[str, object]:
    """Create a consistent, bounded SQLite online backup in a checksummed ZIP.

    The target must not exist. SQLite readers/writers remain enabled. The operation
    has a bounded page-copy deadline, uses short SQLite busy timeouts, and removes
    temporary files on every failure path.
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
    required = source_path.stat().st_size + 65536
    if shutil.disk_usage(target.parent).free < required:
        raise OSError(errno.ENOSPC, "insufficient free space for a safe backup", str(target.parent))

    db_temp: Path | None = None
    archive_temp: Path | None = None
    source_db: sqlite3.Connection | None = None
    backup_db: sqlite3.Connection | None = None
    started = time.monotonic()
    try:
        db_temp = _temporary_file(target.parent, ".elsm-db-")
        archive_temp = _temporary_file(target.parent, ".elsm-archive-")
        source_db = sqlite3.connect(str(source_path), timeout=1)
        backup_db = sqlite3.connect(str(db_temp), timeout=1)
        source_db.execute("PRAGMA busy_timeout=1000")
        backup_db.execute("PRAGMA busy_timeout=1000")

        def check_deadline(status: int, remaining: int, total: int) -> None:
            if time.monotonic() - started > _MAX_BACKUP_SECONDS:
                raise TimeoutError("SQLite backup exceeded the configured 60-second deadline")

        source_db.backup(backup_db, pages=128, progress=check_deadline, sleep=0.05)
        integrity = backup_db.execute("PRAGMA integrity_check").fetchone()[0]
        schema_version = int(backup_db.execute("PRAGMA user_version").fetchone()[0])
        if integrity != "ok":
            raise sqlite3.DatabaseError(f"backup integrity check failed: {integrity}")
        backup_db.close()
        backup_db = None
        source_db.close()
        source_db = None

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
        if archive_temp.stat().st_size > _MAX_ARCHIVE_BYTES:
            raise ValueError("backup archive exceeds the configured size limit")
        with zipfile.ZipFile(archive_temp, "r") as archive:
            if archive.testzip() is not None:
                raise zipfile.BadZipFile("backup archive failed CRC verification")
        with archive_temp.open("r+b") as handle:
            os.fsync(handle.fileno())
        _publish_no_replace(archive_temp, target)
        archive_temp = None
        metadata["archive_bytes"] = target.stat().st_size
        metadata["compression_ratio"] = (target.stat().st_size / size) if size else 1.0
        metadata["archive_sha256"] = _sha256(target)
        return metadata
    finally:
        if backup_db is not None:
            backup_db.close()
        if source_db is not None:
            source_db.close()
        _remove_temporary(db_temp)
        _remove_temporary(archive_temp)


def restore_sqlite_backup(archive_path: str | Path, destination: str | Path) -> dict[str, object]:
    """Verify and restore an archive to a new path without replacing existing data."""
    archive_path = Path(archive_path)
    target = Path(destination)
    if archive_path.is_symlink() or not archive_path.is_file():
        raise FileNotFoundError("backup archive must be an existing regular file")
    if archive_path.stat().st_size > _MAX_ARCHIVE_BYTES:
        raise ValueError("backup archive exceeds the configured size limit")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"restore target already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"restore target directory does not exist: {target.parent}")
    if archive_path.resolve() == target.resolve():
        raise ValueError("restore target must differ from the archive")

    db_temp: Path | None = None
    try:
        db_temp = _temporary_file(target.parent, ".elsm-restore-")
        with zipfile.ZipFile(archive_path, "r") as archive:
            members = archive.infolist()
            names = [member.filename for member in members]
            if len(names) != 2 or set(names) != {_DATABASE_MEMBER, _METADATA_MEMBER}:
                raise zipfile.BadZipFile("archive must contain only the database and metadata members")
            if any(member.file_size > _MAX_BACKUP_BYTES for member in members):
                raise ValueError("backup archive member exceeds the configured size limit")
            info = archive.getinfo(_DATABASE_MEMBER)
            metadata_info = archive.getinfo(_METADATA_MEMBER)
            if info.file_size > _MAX_BACKUP_BYTES:
                raise ValueError("database member exceeds the configured size limit")
            if metadata_info.file_size > _MAX_METADATA_BYTES:
                raise ValueError("backup metadata exceeds the configured size limit")
            if shutil.disk_usage(target.parent).free < info.file_size + 65536:
                raise OSError(errno.ENOSPC, "insufficient free space for a safe restore", str(target.parent))
            metadata_bytes = archive.read(metadata_info)
            metadata = json.loads(metadata_bytes.decode("utf-8"))
            if not isinstance(metadata, dict) or metadata.get("format_version") != 1:
                raise ValueError("unsupported backup metadata format")
            expected_size = metadata.get("database_bytes")
            expected_hash = metadata.get("database_sha256")
            if (isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size < 0
                    or not isinstance(expected_hash, str) or len(expected_hash) != 64
                    or any(character not in "0123456789abcdef" for character in expected_hash)):
                raise ValueError("backup metadata has invalid database size or checksum")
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
        if copied != expected_size or _sha256(db_temp) != expected_hash:
            raise ValueError("backup database checksum or size does not match metadata")
        connection = sqlite3.connect(str(db_temp), timeout=1)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if integrity != "ok":
                raise sqlite3.DatabaseError(f"restored database integrity check failed: {integrity}")
            if version > 2:
                raise ValueError(f"database schema {version} is newer than this ELSM version")
        finally:
            connection.close()
        _publish_no_replace(db_temp, target)
        db_temp = None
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
        _remove_temporary(db_temp)