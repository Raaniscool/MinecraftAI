"""Versioned SQLite persistence for compact cognitive subsystem state.

This module stores JSON state snapshots for the empirical outcome model and
intrinsic-motivation tracker. It does not store full observations, model weights,
optimizer state, or choose actions. Callers explicitly load and save snapshots.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

COGNITIVE_STATE_SCHEMA_VERSION = 1
MAX_STATE_BYTES = 4 * 1024 * 1024
SUPPORTED_SUBSYSTEMS = {
    "transition_outcome_model": 1,
    "intrinsic_motivation": 1,
}


class CognitiveStateConflict(RuntimeError):
    """Raised when a stale writer tries to replace a newer state revision."""


def _required_text(value: Any, field: str, maximum: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{field} must be a non-empty string up to {maximum} characters.")
    return value.strip()


def _json_state(state: Any, expected_version: int) -> str:
    if not isinstance(state, dict):
        raise ValueError("state must be a JSON object.")
    if state.get("version") != expected_version:
        raise ValueError("state version does not match the selected subsystem.")
    try:
        encoded = json.dumps(
            state, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("state must contain only finite JSON-compatible values.") from exc
    if len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
        raise ValueError("cognitive state exceeds the 4 MiB limit.")
    return encoded


def initialize_cognitive_state_schema(connection: sqlite3.Connection) -> None:
    """Create a separate state-snapshot table without changing user_version."""
    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS cognitive_state_snapshots (
                agent_id TEXT NOT NULL,
                subsystem TEXT NOT NULL,
                state_version INTEGER NOT NULL CHECK (state_version > 0),
                revision INTEGER NOT NULL CHECK (revision > 0),
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (agent_id, subsystem),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );
            """
        )


def save_cognitive_state(
    connection: sqlite3.Connection,
    agent_id: str,
    subsystem: str,
    state: dict[str, Any],
    *,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    """Save a JSON snapshot, optionally requiring the caller's known revision.

    expected_revision=None means unconditional last-writer-wins. Supplying a
    revision enables optimistic concurrency and rejects stale updates.
    """
    agent_id = _required_text(agent_id, "agent_id")
    subsystem = _required_text(subsystem, "subsystem", 64)
    if subsystem not in SUPPORTED_SUBSYSTEMS:
        raise ValueError(f"unsupported cognitive subsystem: {subsystem!r}")
    if expected_revision is not None and (
        isinstance(expected_revision, bool)
        or not isinstance(expected_revision, int)
        or expected_revision < 1
    ):
        raise ValueError("expected_revision must be a positive integer or None.")

    state_version = SUPPORTED_SUBSYSTEMS[subsystem]
    state_json = _json_state(state, state_version)
    initialize_cognitive_state_schema(connection)
    now_text = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    with connection:
        if expected_revision is None:
            connection.execute(
                """
                INSERT INTO cognitive_state_snapshots(
                    agent_id, subsystem, state_version, revision, state_json, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(agent_id, subsystem) DO UPDATE SET
                    state_version = excluded.state_version,
                    revision = cognitive_state_snapshots.revision + 1,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (agent_id, subsystem, state_version, state_json, now_text),
            )
        else:
            cursor = connection.execute(
                """
                UPDATE cognitive_state_snapshots
                SET state_version = ?, revision = revision + 1,
                    state_json = ?, updated_at = ?
                WHERE agent_id = ? AND subsystem = ? AND revision = ?
                """,
                (
                    state_version, state_json, now_text,
                    agent_id, subsystem, expected_revision,
                ),
            )
            if cursor.rowcount != 1:
                raise CognitiveStateConflict(
                    "cognitive state revision changed or no snapshot exists; reload before saving."
                )

    row = connection.execute(
        """
        SELECT state_version, revision, updated_at
        FROM cognitive_state_snapshots
        WHERE agent_id = ? AND subsystem = ?
        """,
        (agent_id, subsystem),
    ).fetchone()
    return {
        "agent_id": agent_id,
        "subsystem": subsystem,
        "state_version": int(row["state_version"]),
        "revision": int(row["revision"]),
        "updated_at": str(row["updated_at"]),
        "state_bytes": len(state_json.encode("utf-8")),
    }


def load_cognitive_state(
    connection: sqlite3.Connection,
    agent_id: str,
    subsystem: str,
) -> dict[str, Any] | None:
    """Load a snapshot and validate its stored schema version."""
    agent_id = _required_text(agent_id, "agent_id")
    subsystem = _required_text(subsystem, "subsystem", 64)
    if subsystem not in SUPPORTED_SUBSYSTEMS:
        raise ValueError(f"unsupported cognitive subsystem: {subsystem!r}")
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "cognitive_state_snapshots" not in tables:
        return None
    row = connection.execute(
        """
        SELECT state_version, revision, state_json, updated_at
        FROM cognitive_state_snapshots
        WHERE agent_id = ? AND subsystem = ?
        """,
        (agent_id, subsystem),
    ).fetchone()
    if row is None:
        return None
    expected_version = SUPPORTED_SUBSYSTEMS[subsystem]
    if int(row["state_version"]) != expected_version:
        raise RuntimeError("stored cognitive-state version is incompatible.")
    encoded = row["state_json"]
    if not isinstance(encoded, str) or len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
        raise ValueError("stored cognitive-state payload is invalid or too large.")
    state = json.loads(encoded)
    if not isinstance(state, dict) or state.get("version") != expected_version:
        raise ValueError("stored cognitive-state JSON has an invalid version.")
    return {
        "state": state,
        "state_version": expected_version,
        "revision": int(row["revision"]),
        "updated_at": str(row["updated_at"]),
    }


def save_world_model_state(
    connection: sqlite3.Connection,
    agent_id: str,
    model: Any,
    *,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    from brain.world_model import TransitionOutcomeModel

    if not isinstance(model, TransitionOutcomeModel):
        raise ValueError("model must be a TransitionOutcomeModel.")
    return save_cognitive_state(
        connection,
        agent_id,
        "transition_outcome_model",
        model.state_dict(),
        expected_revision=expected_revision,
    )


def load_world_model_state(
    connection: sqlite3.Connection,
    agent_id: str,
) -> tuple[Any, int] | None:
    from brain.world_model import TransitionOutcomeModel

    loaded = load_cognitive_state(connection, agent_id, "transition_outcome_model")
    if loaded is None:
        return None
    model = TransitionOutcomeModel.from_state_dict(loaded["state"])
    return model, loaded["revision"]


def save_intrinsic_motivation_state(
    connection: sqlite3.Connection,
    agent_id: str,
    state: Any,
    *,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    from brain.motivation import IntrinsicMotivationState

    if not isinstance(state, IntrinsicMotivationState):
        raise ValueError("state must be an IntrinsicMotivationState.")
    return save_cognitive_state(
        connection,
        agent_id,
        "intrinsic_motivation",
        state.state_dict(),
        expected_revision=expected_revision,
    )


def load_intrinsic_motivation_state(
    connection: sqlite3.Connection,
    agent_id: str,
) -> tuple[Any, int] | None:
    from brain.motivation import IntrinsicMotivationState

    loaded = load_cognitive_state(connection, agent_id, "intrinsic_motivation")
    if loaded is None:
        return None
    state = IntrinsicMotivationState.from_state_dict(loaded["state"])
    return state, loaded["revision"]
