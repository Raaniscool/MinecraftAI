"""SQLite persistence for MINEBRAIN observations, events, decisions, and PPO data."""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from brain.actions import ACTION_NAMES, ACTION_PARAMETER_HEADS

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "minebrain_memory.sqlite3"
SCHEMA_VERSION = 7

ALLOWED_ACTIONS = set(ACTION_NAMES)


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
    """Create or safely extend the schema; reject databases from newer versions."""
    current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if current_version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Memory database schema {current_version} is newer than "
            f"this program supports ({SCHEMA_VERSION})."
        )

    existing_transition = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'transitions'"
    ).fetchone()
    if existing_transition:
        transition_columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(transitions)"
            ).fetchall()
        }
        if {"observation_json", "next_observation_json"} & transition_columns:
            raise RuntimeError(
                "This experience database uses the older duplicated-observation "
                "schema. Stop MINEBRAIN and run "
                "'python -m memory.optimize' to create a backup and safely compact it."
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

            CREATE TABLE IF NOT EXISTS decisions (
                decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                action_name TEXT NOT NULL,
                action_parameters_json TEXT NOT NULL DEFAULT '{}',
                duration_ticks INTEGER NOT NULL,
                value_estimate REAL NOT NULL,
                probabilities_json TEXT NOT NULL,
                policy_context_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                UNIQUE (agent_id, run_id, observation_sequence),
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id),
                FOREIGN KEY (agent_id, run_id, observation_sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            );

            CREATE INDEX IF NOT EXISTS idx_decisions_run
                ON decisions(agent_id, run_id, decision_id);

            CREATE TABLE IF NOT EXISTS transitions (
                transition_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                next_observation_sequence INTEGER,
                action_index INTEGER NOT NULL,
                action_name TEXT NOT NULL,
                action_parameters_json TEXT NOT NULL DEFAULT '{}',
                old_log_probability REAL NOT NULL,
                value_estimate REAL NOT NULL,
                reward REAL NOT NULL,
                reward_components_json TEXT NOT NULL,
                done INTEGER NOT NULL CHECK (done IN (0, 1)),
                created_at TEXT NOT NULL,
                UNIQUE (agent_id, run_id, observation_sequence),
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id),
                FOREIGN KEY (agent_id, run_id, observation_sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            );

            CREATE INDEX IF NOT EXISTS idx_transitions_run
                ON transitions(agent_id, run_id, transition_id);

            CREATE TABLE IF NOT EXISTS training_updates (
                training_update_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                update_count INTEGER NOT NULL,
                total_timesteps INTEGER NOT NULL,
                batch_size INTEGER NOT NULL,
                policy_loss REAL NOT NULL,
                value_loss REAL NOT NULL,
                entropy REAL NOT NULL,
                approx_kl REAL NOT NULL,
                clip_fraction REAL NOT NULL,
                reward_mean REAL NOT NULL,
                reward_sum REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id)
            );

            CREATE INDEX IF NOT EXISTS idx_training_updates_run
                ON training_updates(agent_id, run_id, update_count);

            CREATE TABLE IF NOT EXISTS entity_associations (
                agent_id TEXT NOT NULL,
                entity_type_id INTEGER NOT NULL CHECK (entity_type_id > 0),
                observations INTEGER NOT NULL DEFAULT 0 CHECK (observations >= 0),
                harm_count INTEGER NOT NULL DEFAULT 0 CHECK (harm_count >= 0),
                health_loss_total REAL NOT NULL DEFAULT 0.0
                    CHECK (health_loss_total >= 0.0),
                death_count INTEGER NOT NULL DEFAULT 0 CHECK (death_count >= 0),
                last_seen_ms INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (agent_id, entity_type_id),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );

            CREATE INDEX IF NOT EXISTS idx_entity_associations_agent
                ON entity_associations(agent_id, observations DESC);

            CREATE TABLE IF NOT EXISTS important_episodes (
                memory_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                salience REAL NOT NULL CHECK (salience >= 0.0 AND salience <= 1.0),
                surprise REAL NOT NULL CHECK (surprise >= 0.0 AND surprise <= 1.0),
                reason_code TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (agent_id, run_id, sequence),
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id),
                FOREIGN KEY (agent_id, run_id, sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            );

            CREATE INDEX IF NOT EXISTS idx_important_episodes_rank
                ON important_episodes(agent_id, salience DESC, memory_id DESC);

            CREATE TABLE IF NOT EXISTS episode_entity_links (
                memory_id INTEGER NOT NULL,
                agent_id TEXT NOT NULL,
                entity_type_id INTEGER NOT NULL CHECK (entity_type_id > 0),
                PRIMARY KEY (memory_id, entity_type_id),
                FOREIGN KEY (memory_id) REFERENCES important_episodes(memory_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (agent_id, entity_type_id)
                    REFERENCES entity_associations(agent_id, entity_type_id)
            );

            CREATE INDEX IF NOT EXISTS idx_episode_entity_links_lookup
                ON episode_entity_links(agent_id, entity_type_id, memory_id);
            """
        )
        # Migrate v3 databases in place without touching observations or weights.
        for table_name in ("decisions", "transitions"):
            columns = {
                row["name"]
                for row in connection.execute(
                    f"PRAGMA table_info({table_name})"
                ).fetchall()
            }
            if "action_parameters_json" not in columns:
                connection.execute(
                    f"ALTER TABLE {table_name} "
                    "ADD COLUMN action_parameters_json TEXT NOT NULL DEFAULT '{}'"
                )
            if table_name == "decisions" and "policy_context_json" not in columns:
                connection.execute(
                    "ALTER TABLE decisions "
                    "ADD COLUMN policy_context_json TEXT NOT NULL DEFAULT '{}'"
                )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def migrate_compact_transitions(connection: sqlite3.Connection) -> None:
    """Replace duplicated transition observations with references to records.

    The caller must create a verified backup before invoking this migration.
    """
    current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if current_version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Memory database schema {current_version} is newer than "
            f"this program supports ({SCHEMA_VERSION})."
        )

    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if "transitions" not in tables:
        raise RuntimeError("The experience database has no transitions table.")

    columns = {
        row["name"] for row in connection.execute(
            "PRAGMA table_info(transitions)"
        ).fetchall()
    }
    duplicated_columns = {"observation_json", "next_observation_json"}
    if not duplicated_columns.issubset(columns):
        # Schema 5 already uses sequence references instead of duplicated
        # observation JSON. The schema initializer adds new auxiliary tables.
        if current_version >= 5:
            return
        raise RuntimeError(
            "The transitions table does not match the expected legacy schema; "
            "no migration was applied."
        )

    connection.execute("SAVEPOINT compact_transition_migration")
    try:
        if "action_parameters_json" not in columns:
            connection.execute(
                "ALTER TABLE transitions ADD COLUMN "
                "action_parameters_json TEXT NOT NULL DEFAULT '{}'"
            )

        connection.execute(
            """
            CREATE TABLE transitions_compact (
                transition_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                next_observation_sequence INTEGER,
                action_index INTEGER NOT NULL,
                action_name TEXT NOT NULL,
                action_parameters_json TEXT NOT NULL DEFAULT '{}',
                old_log_probability REAL NOT NULL,
                value_estimate REAL NOT NULL,
                reward REAL NOT NULL,
                reward_components_json TEXT NOT NULL,
                done INTEGER NOT NULL CHECK (done IN (0, 1)),
                created_at TEXT NOT NULL,
                UNIQUE (agent_id, run_id, observation_sequence),
                FOREIGN KEY (agent_id, run_id)
                    REFERENCES runs(agent_id, run_id),
                FOREIGN KEY (agent_id, run_id, observation_sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO transitions_compact(
                transition_id, agent_id, run_id,
                observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            )
            SELECT
                transition_id, agent_id, run_id,
                observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            FROM transitions
            """
        )
        connection.execute("DROP TABLE transitions")
        connection.execute(
            "ALTER TABLE transitions_compact RENAME TO transitions"
        )
        connection.execute(
            """
            CREATE INDEX idx_transitions_run
            ON transitions(agent_id, run_id, transition_id)
            """
        )
        foreign_key_errors = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()
        if foreign_key_errors:
            raise RuntimeError(
                "Foreign-key validation failed during compaction. "
                f"First issue: {tuple(foreign_key_errors[0])}"
            )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute("RELEASE SAVEPOINT compact_transition_migration")
    except Exception:
        connection.execute("ROLLBACK TO SAVEPOINT compact_transition_migration")
        connection.execute("RELEASE SAVEPOINT compact_transition_migration")
        raise


def _required_text(value: Any, field: str, max_length: int = 128) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string.")
    value = value.strip()
    if len(value) > max_length:
        raise ValueError(f"{field} is longer than {max_length} characters.")
    return value


def _finite_number(value: Any, field: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
    ):
        raise ValueError(f"{field} must be a finite number.")
    return float(value)


def record_message(
    connection: sqlite3.Connection, message: dict[str, Any]
) -> int:
    """Validate and persist one observation or event message."""
    if not isinstance(message, dict):
        raise ValueError("Each incoming message must be a JSON object.")

    protocol_version = message.get("protocol_version")
    if isinstance(protocol_version, bool) or protocol_version != 1:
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
        raise ValueError(
            f"Message contains invalid JSON data or timestamp: {error}"
        ) from error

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

        if message_type == "event" and payload.get("event_type") == "run_ended":
            connection.execute(
                """
                UPDATE runs
                SET status = 'completed', ended_at = ?
                WHERE agent_id = ? AND run_id = ?
                """,
                (sent_at, agent_id, run_id),
            )

    return int(cursor.lastrowid)


def record_decision(
    connection: sqlite3.Connection,
    agent_id: str,
    run_id: str,
    observation_sequence: int,
    decision: dict[str, Any],
) -> int:
    """Persist the policy's selected action and diagnostic outputs."""
    agent_id = _required_text(agent_id, "agent_id")
    run_id = _required_text(run_id, "run_id")

    if (
        isinstance(observation_sequence, bool)
        or not isinstance(observation_sequence, int)
        or observation_sequence < 1
    ):
        raise ValueError("observation_sequence must be a positive integer.")
    if not isinstance(decision, dict):
        raise ValueError("decision must be an object.")

    action_name = decision.get("action_name")
    if action_name not in ALLOWED_ACTIONS:
        raise ValueError(f"Action is not allowlisted: {action_name!r}")

    duration_ticks = decision.get("duration_ticks")
    if (
        isinstance(duration_ticks, bool)
        or not isinstance(duration_ticks, int)
        or not 1 <= duration_ticks <= 20
    ):
        raise ValueError("duration_ticks must be an integer between 1 and 20.")

    value_estimate = _finite_number(decision.get("value_estimate"), "value_estimate")
    probabilities = decision.get("probabilities")
    if not isinstance(probabilities, list) or not probabilities:
        raise ValueError("probabilities must be a non-empty list.")
    if len(probabilities) != len(ACTION_NAMES):
        raise ValueError(
            f"probabilities must contain exactly {len(ACTION_NAMES)} action values."
        )
    normalized_probabilities = [
        _finite_number(value, "probability") for value in probabilities
    ]
    if any(value < 0.0 for value in normalized_probabilities):
        raise ValueError("probabilities must be non-negative.")
    if not math.isclose(sum(normalized_probabilities), 1.0, abs_tol=1e-4):
        raise ValueError("probabilities must sum to 1.")

    action_parameters = decision.get("action_parameters", {})
    if not isinstance(action_parameters, dict):
        raise ValueError("action_parameters must be an object.")
    expected_parameters = ACTION_PARAMETER_HEADS.get(action_name, ())
    if set(action_parameters) != set(expected_parameters):
        raise ValueError(
            f"{action_name} requires exactly these parameters: "
            f"{list(expected_parameters)}."
        )
    for parameter_name, parameter_value in action_parameters.items():
        if isinstance(parameter_value, bool) or not isinstance(parameter_value, int):
            raise ValueError(f"{parameter_name} must be an integer.")
    action_parameters_json = json.dumps(
        action_parameters, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    policy_context = decision.get("policy_context", {})
    if not isinstance(policy_context, dict):
        raise ValueError("policy_context must be an object.")
    policy_context_json = json.dumps(
        policy_context, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    probabilities_json = json.dumps(
        normalized_probabilities, separators=(",", ":"), allow_nan=False
    )
    created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    with connection:
        cursor = connection.execute(
            """
            INSERT INTO decisions(
                agent_id, run_id, observation_sequence, action_name,
                action_parameters_json, duration_ticks, value_estimate,
                probabilities_json, policy_context_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                run_id,
                observation_sequence,
                action_name,
                action_parameters_json,
                duration_ticks,
                value_estimate,
                probabilities_json,
                policy_context_json,
                created_at,
            ),
        )

    return int(cursor.lastrowid)


def record_transition(
    connection: sqlite3.Connection,
    *,
    agent_id: str,
    run_id: str,
    observation_sequence: int,
    next_observation_sequence: int | None,
    action_index: int,
    action_name: str,
    action_parameters: dict[str, Any],
    old_log_probability: float,
    value_estimate: float,
    reward: float,
    reward_components: dict[str, float],
    done: bool,
) -> int:
    """Persist one observation/action/reward/next-observation transition."""
    agent_id = _required_text(agent_id, "agent_id")
    run_id = _required_text(run_id, "run_id")
    if (
        isinstance(observation_sequence, bool)
        or not isinstance(observation_sequence, int)
        or observation_sequence < 1
    ):
        raise ValueError("observation_sequence must be a positive integer.")
    if next_observation_sequence is not None and (
        isinstance(next_observation_sequence, bool)
        or not isinstance(next_observation_sequence, int)
        or next_observation_sequence < 1
    ):
        raise ValueError("next_observation_sequence must be null or a positive integer.")
    if isinstance(action_index, bool) or not isinstance(action_index, int):
        raise ValueError("action_index must be an integer.")
    if not 0 <= action_index < len(ACTION_NAMES):
        raise ValueError("action_index is outside the action space.")
    if action_name not in ALLOWED_ACTIONS:
        raise ValueError(f"Action is not allowlisted: {action_name!r}")
    if ACTION_NAMES[action_index] != action_name:
        raise ValueError("action_index and action_name do not match.")
    if not isinstance(action_parameters, dict):
        raise ValueError("action_parameters must be an object.")
    expected_parameters = ACTION_PARAMETER_HEADS.get(action_name, ())
    if set(action_parameters) != set(expected_parameters):
        raise ValueError(
            f"{action_name} requires exactly these parameters: "
            f"{list(expected_parameters)}."
        )
    for parameter_name, parameter_value in action_parameters.items():
        if isinstance(parameter_value, bool) or not isinstance(parameter_value, int):
            raise ValueError(f"{parameter_name} must be an integer.")
    action_parameters_json = json.dumps(
        action_parameters, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    old_log_probability = _finite_number(
        old_log_probability, "old_log_probability"
    )
    value_estimate = _finite_number(value_estimate, "value_estimate")
    reward = _finite_number(reward, "reward")
    if not isinstance(done, bool):
        raise ValueError("done must be a boolean.")
    if not isinstance(reward_components, dict):
        raise ValueError("reward_components must be an object.")

    for sequence, field_name in (
        (observation_sequence, "observation_sequence"),
        (next_observation_sequence, "next_observation_sequence"),
    ):
        if sequence is None:
            continue
        record = connection.execute(
            """
            SELECT message_type FROM records
            WHERE agent_id = ? AND run_id = ? AND sequence = ?
            """,
            (agent_id, run_id, sequence),
        ).fetchone()
        if record is None or record["message_type"] != "observation":
            raise ValueError(
                f"{field_name} must reference a stored observation record."
            )

    components_json = json.dumps(
        reward_components, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    with connection:
        cursor = connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                run_id,
                observation_sequence,
                next_observation_sequence,
                action_index,
                action_name,
                action_parameters_json,
                old_log_probability,
                value_estimate,
                reward,
                components_json,
                int(done),
                created_at,
            ),
        )
    return int(cursor.lastrowid)


def record_training_update(
    connection: sqlite3.Connection,
    *,
    agent_id: str,
    run_id: str,
    metrics: dict[str, float],
) -> int:
    """Persist scalar metrics for one PPO update."""
    agent_id = _required_text(agent_id, "agent_id")
    run_id = _required_text(run_id, "run_id")
    if not isinstance(metrics, dict):
        raise ValueError("metrics must be an object.")

    integer_fields = ("update_count", "total_timesteps", "batch_size")
    values: dict[str, int | float] = {}
    for field in integer_fields:
        value = metrics.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{field} must be numeric.")
        if not math.isfinite(float(value)) or int(value) != value or value < 0:
            raise ValueError(f"{field} must be a non-negative integer.")
        values[field] = int(value)

    float_fields = (
        "policy_loss",
        "value_loss",
        "entropy",
        "approx_kl",
        "clip_fraction",
        "reward_mean",
        "reward_sum",
    )
    for field in float_fields:
        values[field] = _finite_number(metrics.get(field), field)

    created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with connection:
        cursor = connection.execute(
            """
            INSERT INTO training_updates(
                agent_id, run_id, update_count, total_timesteps, batch_size,
                policy_loss, value_loss, entropy, approx_kl, clip_fraction,
                reward_mean, reward_sum, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                run_id,
                values["update_count"],
                values["total_timesteps"],
                values["batch_size"],
                values["policy_loss"],
                values["value_loss"],
                values["entropy"],
                values["approx_kl"],
                values["clip_fraction"],
                values["reward_mean"],
                values["reward_sum"],
                created_at,
            ),
        )
    return int(cursor.lastrowid)
