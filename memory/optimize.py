"""Back up and compact MINEBRAIN's legacy experience database.

Stop the body agent and brain server before running:
    python -m memory.optimize
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

from .store import DEFAULT_DB_PATH, SCHEMA_VERSION, migrate_compact_transitions


def _database_bytes(connection: sqlite3.Connection) -> int:
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    return page_count * page_size


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Create a verified backup, remove duplicated transition JSON, "
            "and reclaim unused SQLite pages."
        )
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument(
        "--backup",
        type=Path,
        help="Backup destination (default: <database>.pre-compact.sqlite3).",
    )
    parser.add_argument(
        "--overwrite-backup",
        action="store_true",
        help="Replace an existing backup file. Use only after checking it.",
    )
    args = parser.parse_args()

    database_path = args.db.expanduser().resolve()
    if not database_path.is_file():
        parser.error(f"Experience database does not exist: {database_path}")

    backup_path = (
        args.backup.expanduser().resolve()
        if args.backup
        else database_path.with_name(
            database_path.stem + ".pre-compact.sqlite3"
        )
    )
    if backup_path == database_path:
        parser.error("Backup path must be different from the database path.")
    if backup_path.exists() and not args.overwrite_backup:
        parser.error(
            f"Backup already exists: {backup_path}. Choose another --backup path "
            "or explicitly pass --overwrite-backup."
        )
    backup_path.parent.mkdir(parents=True, exist_ok=True)

    source = sqlite3.connect(database_path, timeout=30.0)
    source.row_factory = sqlite3.Row
    try:
        before_bytes = _database_bytes(source)
        wal_path = Path(str(database_path) + "-wal")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        backup_bytes = before_bytes + wal_bytes
        reserve_bytes = 64 * 1024 * 1024
        database_device = database_path.parent.stat().st_dev
        backup_device = backup_path.parent.stat().st_dev

        database_free = shutil.disk_usage(database_path.parent).free
        backup_free = shutil.disk_usage(backup_path.parent).free
        if database_device == backup_device:
            required_free = (2 * backup_bytes) + (2 * reserve_bytes)
            if database_free < required_free:
                parser.error(
                    "Not enough free space on the database/backup volume. "
                    "A safe backup plus SQLite VACUUM needs approximately "
                    f"{required_free / 1024 / 1024:.1f} MiB free; "
                    f"currently available: {database_free / 1024 / 1024:.1f} MiB."
                )
        else:
            database_required = backup_bytes + reserve_bytes
            backup_required = backup_bytes + reserve_bytes
            if database_free < database_required or backup_free < backup_required:
                parser.error(
                    "Not enough free space for a separate-volume backup and "
                    "VACUUM. Required: "
                    f"{database_required / 1024 / 1024:.1f} MiB on the database "
                    f"volume and {backup_required / 1024 / 1024:.1f} MiB on the "
                    f"backup volume. Available: "
                    f"{database_free / 1024 / 1024:.1f} MiB and "
                    f"{backup_free / 1024 / 1024:.1f} MiB."
                )

        backup_connection = sqlite3.connect(backup_path, timeout=30.0)
        try:
            source.backup(backup_connection)
            backup_integrity = backup_connection.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
            if backup_integrity != "ok":
                raise RuntimeError(
                    f"Backup integrity check failed: {backup_integrity}"
                )
        finally:
            backup_connection.close()

        if not backup_path.is_file() or backup_path.stat().st_size == 0:
            raise RuntimeError("Backup verification failed: backup file is empty.")

        source.execute("PRAGMA foreign_keys = ON")
        legacy_version = int(source.execute("PRAGMA user_version").fetchone()[0])
        transition_count = int(
            source.execute("SELECT COUNT(*) FROM transitions").fetchone()[0]
        )
        migrate_compact_transitions(source)
        source.commit()

        integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_key_errors = source.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != "ok" or foreign_key_errors:
            raise RuntimeError(
                "Post-migration verification failed. Keep the backup and do not "
                f"start MINEBRAIN. integrity={integrity!r}, "
                f"foreign_key_errors={len(foreign_key_errors)}."
            )

        checkpoint = source.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if checkpoint and int(checkpoint[0]) != 0:
            raise RuntimeError(
                "SQLite could not fully checkpoint its write-ahead log. "
                "Stop other database users and rerun the compaction command."
            )

        source.execute("VACUUM")
        after_bytes = _database_bytes(source)
        final_version = int(source.execute("PRAGMA user_version").fetchone()[0])
    finally:
        source.close()

    if final_version != SCHEMA_VERSION:
        raise RuntimeError(
            f"Expected schema {SCHEMA_VERSION}, found {final_version}. "
            f"Preserve the backup at {backup_path}."
        )

    print("MINEBRAIN EXPERIENCE DATABASE COMPACTED")
    print(f"Database: {database_path}")
    print(f"Verified backup: {backup_path}")
    print(f"Transitions preserved: {transition_count:,}")
    print(f"Schema: {legacy_version} -> {final_version}")
    print(f"Before: {before_bytes / 1024 / 1024:.2f} MiB")
    print(f"After:  {after_bytes / 1024 / 1024:.2f} MiB")
    saved = before_bytes - after_bytes
    print(f"Reclaimed: {saved / 1024 / 1024:.2f} MiB")


if __name__ == "__main__":
    main()
