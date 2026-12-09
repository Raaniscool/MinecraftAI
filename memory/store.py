"""SQLite persistence for MINEBRAIN observations and events.

The database stores what the agent experienced. It does not train or modify
the agent's neural network.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "minebrain_memory.sqlite3"
SCHEMA_VERSION = 1


def open_database(path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open the memory database, creating its directory and schema if needed."""
    database_path = Path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(database_path, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    initialize_schema(connection)
    return connection


def initialize_schema(connection: sqlite3.Connection) -> None:
    """Create the initial schema and reject databases from newer versions."""
    current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if current_version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Memory database schema {current_version} is newer than "
            f"this program supports ({SCHEMA_VERSION})."
        )

    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL CHECK (status IN ('active', 'completed')),
                PRIMARY KEY (agent_id, run_id),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );

            CREATE TABLE IF NOT EXISTS records (
                record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL CHECK (sequence > 0),
                message_type TEXT NOT NULL CHECK (
                    message_type IN ('observation', 'event')
                ),
                sent_at_ms INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE (agent_id, run_id, sequence),
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id)
            );

            CREATE INDEX IF NOT EXISTS idx_records_run_sequence
                ON records(agent_id, run_id, sequence);

            CREATE INDEX IF NOT EXISTS idx_records_type_time
                ON records(message_type, sent_at_ms);
            """
        )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _required_text(value: Any, field: str, max_length: int = 128) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string.")
    value = value.strip()
    if len(value) > max_length:
        raise ValueError(f"{field} is longer than {max_length} characters.")
    return value


def record_message(
    connection: sqlite3.Connection, message: dict[str, Any]
) -> int:
    """Validate and persist one observation or event message.

    Sequence numbers are unique across all records for an agent/run. Duplicate
    messages are rejected rather than silently counted twice.
    """
    if not isinstance(message, dict):
        raise ValueError("Each incoming message must be a JSON object.")

    protocol_version = message.get("protocol_version")
    if protocol_version != 1:
        raise ValueError(f"Unsupported protocol_version: {protocol_version!r}")

    message_type = message.get("message_type")
    if message_type not in ("observation", "event"):
        raise ValueError(f"Unsupported message_type: {message_type!r}")

    agent_id = _required_text(message.get("agent_id"), "agent_id")
    run_id = _required_text(message.get("run_id"), "run_id")
    sequence = message.get("sequence")
    sent_at_ms = message.get("sent_at_ms")
    payload = message.get("payload")

    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ValueError("sequence must be a positive integer.")
    if isinstance(sent_at_ms, bool) or not isinstance(sent_at_ms, int):
        raise ValueError("sent_at_ms must be an integer.")
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object.")

    try:
        payload_json = json.dumps(
            payload, separators=(",", ":"), sort_keys=True, allow_nan=False
        )
        sent_at = datetime.fromtimestamp(
            sent_at_ms / 1000.0, tz=timezone.utc
        ).isoformat(timespec="milliseconds")
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Message contains invalid JSON data or timestamp: {error}") from error

    created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    with connection:
        connection.execute(
            "INSERT OR IGNORE INTO agents(agent_id, created_at) VALUES (?, ?)",
            (agent_id, created_at),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO runs(agent_id, run_id, started_at, status)
            VALUES (?, ?, ?, 'active')
            """,
            (agent_id, run_id, sent_at),
        )
        cursor = connection.execute(
            """
            INSERT INTO records(
                agent_id, run_id, sequence, message_type,
                sent_at_ms, recorded_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                run_id,
                sequence,
                message_type,
                sent_at_ms,
                created_at,
                payload_json,
            ),
        )

        if (
            message_type == "event"
            and payload.get("event_type") == "run_ended"
        ):
            connection.execute(
                """
                UPDATE runs
                SET status = 'completed', ended_at = ?
                WHERE agent_id = ? AND run_id = ?
                """,
                (sent_at, agent_id, run_id),
            )

    return int(cursor.lastrowid)
