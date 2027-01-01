"""Tests for MINEBRAIN's persistent memory store."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from memory.store import (
    open_database,
    record_decision,
    record_message,
    record_training_update,
    record_transition,
    SCHEMA_VERSION,
    migrate_compact_transitions,
)
from brain.actions import ACTION_NAMES


class MemoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test_memory.sqlite3"
        self.connection = open_database(self.database_path)

    def tearDown(self) -> None:
        self.connection.close()
        self.temp_dir.cleanup()

    @staticmethod
    def make_message(
        message_type: str, sequence: int, payload: dict
    ) -> dict:
        return {
            "protocol_version": 1,
            "message_type": message_type,
            "agent_id": "minebrain-test",
            "run_id": "run-test-001",
            "sequence": sequence,
            "sent_at_ms": 1_798_000_000_000,
            "payload": payload,
        }

    def test_persists_observation_and_event(self) -> None:
        observation = self.make_message(
            "observation",
            1,
            {
                "observation_id": 1,
                "position": {"x": 1.5, "y": 64, "z": -2.5},
                "health": 20,
            },
        )
        event = self.make_message(
            "event",
            2,
            {"event_type": "health_decreased", "previous": 20, "current": 16},
        )

        record_message(self.connection, observation)
        record_message(self.connection, event)

        rows = self.connection.execute(
            "SELECT message_type, payload_json FROM records ORDER BY sequence"
        ).fetchall()
        self.assertEqual([row["message_type"] for row in rows], ["observation", "event"])
        self.assertIn('"health":20', rows[0]["payload_json"])

        run = self.connection.execute(
            "SELECT status FROM runs WHERE run_id = 'run-test-001'"
        ).fetchone()
        self.assertEqual(run["status"], "active")

    def test_run_ended_marks_run_completed(self) -> None:
        record_message(
            self.connection,
            self.make_message("event", 1, {"event_type": "run_started"}),
        )
        record_message(
            self.connection,
            self.make_message("event", 2, {"event_type": "run_ended"}),
        )

        run = self.connection.execute(
            "SELECT status, ended_at FROM runs WHERE run_id = 'run-test-001'"
        ).fetchone()
        self.assertEqual(run["status"], "completed")
        self.assertIsNotNone(run["ended_at"])

    def test_rejects_duplicate_sequence(self) -> None:
        message = self.make_message("event", 1, {"event_type": "spawned"})
        record_message(self.connection, message)
        with self.assertRaises(sqlite3.IntegrityError):
            record_message(self.connection, message)

    def test_records_policy_decision_for_observation(self) -> None:
        observation = self.make_message(
            "observation", 1, {"health": 20, "hunger": 20}
        )
        record_message(self.connection, observation)
        decision = {
            "action_name": "forward",
            "duration_ticks": 8,
            "value_estimate": 0.0,
            "probabilities": [1.0 / len(ACTION_NAMES)] * len(ACTION_NAMES),
            "policy_context": {
                "encoder_schema_version": 9,
                "memory_features": [0.5] * 10,
                "entity_features": [0.25] * 32,
            },
        }
        record_decision(
            self.connection, "minebrain-test", "run-test-001", 1, decision
        )
        row = self.connection.execute(
            "SELECT action_name, duration_ticks, policy_context_json FROM decisions"
        ).fetchone()
        self.assertEqual(row["action_name"], "forward")
        self.assertEqual(row["duration_ticks"], 8)
        policy_context = json.loads(row["policy_context_json"])
        self.assertEqual(policy_context["encoder_schema_version"], 9)
        self.assertEqual(len(policy_context["memory_features"]), 10)
        self.assertEqual(len(policy_context["entity_features"]), 32)

    def test_rejects_non_allowlisted_decision(self) -> None:
        observation = self.make_message(
            "observation", 1, {"health": 20, "hunger": 20}
        )
        record_message(self.connection, observation)
        decision = {
            "action_name": "craft_diamond_sword",
            "duration_ticks": 8,
            "value_estimate": 0.0,
            "probabilities": [1.0 / 9.0] * 9,
        }
        with self.assertRaises(ValueError):
            record_decision(
                self.connection, "minebrain-test", "run-test-001", 1, decision
            )

    def test_persists_transition_and_training_metrics(self) -> None:
        observation = self.make_message(
            "observation",
            1,
            {
                "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                "health": 20,
                "hunger": 20,
            },
        )
        next_observation = self.make_message(
            "observation",
            2,
            {
                "position": {"x": 5.0, "y": 64.0, "z": 0.0},
                "health": 20,
                "hunger": 20,
            },
        )
        record_message(self.connection, observation)
        record_message(self.connection, next_observation)

        record_transition(
            self.connection,
            agent_id="minebrain-test",
            run_id="run-test-001",
            observation_sequence=1,
            next_observation_sequence=2,
            action_index=1,
            action_name="forward",
            action_parameters={},
            old_log_probability=-2.1972,
            value_estimate=0.0,
            reward=0.99,
            reward_components={"discovery": 1.0, "step_cost": -0.01},
            done=False,
        )
        transition = self.connection.execute(
            "SELECT reward, done, action_name FROM transitions"
        ).fetchone()
        self.assertAlmostEqual(transition["reward"], 0.99)
        self.assertEqual(transition["done"], 0)
        self.assertEqual(transition["action_name"], "forward")

        metrics = {
            "update_count": 1.0,
            "total_timesteps": 8.0,
            "batch_size": 8.0,
            "policy_loss": 0.01,
            "value_loss": 0.25,
            "entropy": 2.19,
            "approx_kl": 0.001,
            "clip_fraction": 0.0,
            "reward_mean": 0.1,
            "reward_sum": 0.8,
        }
        record_training_update(
            self.connection,
            agent_id="minebrain-test",
            run_id="run-test-001",
            metrics=metrics,
        )
        update = self.connection.execute(
            "SELECT update_count, batch_size FROM training_updates"
        ).fetchone()
        self.assertEqual(update["update_count"], 1)
        self.assertEqual(update["batch_size"], 8)

    def test_schema_v2_database_upgrades_without_losing_records(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy_v2.sqlite3"
        legacy = sqlite3.connect(legacy_path)
        legacy.executescript(
            """
            CREATE TABLE agents (
                agent_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            CREATE TABLE runs (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL,
                PRIMARY KEY (agent_id, run_id)
            );
            CREATE TABLE records (
                record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                message_type TEXT NOT NULL,
                sent_at_ms INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE (agent_id, run_id, sequence)
            );
            CREATE TABLE decisions (
                decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                action_name TEXT NOT NULL,
                duration_ticks INTEGER NOT NULL,
                value_estimate REAL NOT NULL,
                probabilities_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            INSERT INTO agents VALUES ('legacy-agent', '2026-12-01T00:00:00Z');
            INSERT INTO runs VALUES (
                'legacy-agent', 'legacy-run', '2026-12-01T00:00:00Z',
                NULL, 'completed'
            );
            INSERT INTO records VALUES (
                1, 'legacy-agent', 'legacy-run', 1, 'observation',
                1790000000000, '2026-12-01T00:00:00Z', '{"health":20}'
            );
            PRAGMA user_version = 2;
            """
        )
        legacy.close()

        upgraded = open_database(legacy_path)
        try:
            version = upgraded.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, SCHEMA_VERSION)
            record = upgraded.execute(
                "SELECT payload_json FROM records WHERE record_id = 1"
            ).fetchone()
            self.assertEqual(record["payload_json"], '{"health":20}')
            tables = {
                row["name"]
                for row in upgraded.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn("transitions", tables)
            self.assertIn("training_updates", tables)
        finally:
            upgraded.close()

    def test_schema_v4_compacts_transition_json_without_losing_experiences(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy_v4.sqlite3"
        legacy = sqlite3.connect(legacy_path)
        legacy.row_factory = sqlite3.Row
        legacy.execute("PRAGMA foreign_keys = ON")
        legacy.executescript(
            """
            CREATE TABLE agents (
                agent_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            CREATE TABLE runs (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL,
                PRIMARY KEY (agent_id, run_id),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );
            CREATE TABLE records (
                record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                message_type TEXT NOT NULL,
                sent_at_ms INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE (agent_id, run_id, sequence),
                FOREIGN KEY (agent_id, run_id) REFERENCES runs(agent_id, run_id)
            );
            CREATE TABLE transitions (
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
                done INTEGER NOT NULL,
                observation_json TEXT NOT NULL,
                next_observation_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (agent_id, run_id, observation_sequence),
                FOREIGN KEY (agent_id, run_id) REFERENCES runs(agent_id, run_id),
                FOREIGN KEY (agent_id, run_id, observation_sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            );
            CREATE INDEX idx_transitions_run
                ON transitions(agent_id, run_id, transition_id);
            INSERT INTO agents VALUES ('agent', '2026-12-01T00:00:00Z');
            INSERT INTO runs VALUES (
                'agent', 'run', '2026-12-01T00:00:00Z', NULL, 'active'
            );
            INSERT INTO records VALUES (
                1, 'agent', 'run', 1, 'observation', 1790000000000,
                '2026-12-01T00:00:00Z', '{"health":20}'
            );
            INSERT INTO records VALUES (
                2, 'agent', 'run', 2, 'observation', 1790000001000,
                '2026-12-01T00:00:01Z', '{"health":19}'
            );
            INSERT INTO transitions VALUES (
                7, 'agent', 'run', 1, 2, 1, 'forward', '{}',
                -2.0, 0.25, 0.75, '{"discovery":1.0}', 0,
                '{"health":20}', '{"health":19}', '2026-12-01T00:00:01Z'
            );
            PRAGMA user_version = 4;
            """
        )

        try:
            migrate_compact_transitions(legacy)
            self.assertEqual(
                legacy.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
            transition_columns = {
                row["name"]
                for row in legacy.execute("PRAGMA table_info(transitions)")
            }
            self.assertNotIn("observation_json", transition_columns)
            self.assertNotIn("next_observation_json", transition_columns)

            transition = legacy.execute(
                """
                SELECT transition_id, observation_sequence,
                       next_observation_sequence, action_name, reward, done
                FROM transitions
                """
            ).fetchone()
            self.assertEqual(transition["transition_id"], 7)
            self.assertEqual(transition["observation_sequence"], 1)
            self.assertEqual(transition["next_observation_sequence"], 2)
            self.assertEqual(transition["action_name"], "forward")
            self.assertAlmostEqual(transition["reward"], 0.75)
            self.assertEqual(transition["done"], 0)
            self.assertEqual(
                legacy.execute("SELECT COUNT(*) FROM records").fetchone()[0],
                2,
            )
            self.assertEqual(legacy.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            legacy.close()

    def test_schema_v6_adds_policy_context_without_losing_decisions(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy_v6.sqlite3"
        legacy = open_database(legacy_path)
        observation = self.make_message("observation", 1, {"health": 20, "hunger": 20})
        record_message(legacy, observation)
        decision = {
            "action_name": "forward",
            "duration_ticks": 8,
            "value_estimate": 0.0,
            "probabilities": [1.0 / len(ACTION_NAMES)] * len(ACTION_NAMES),
        }
        record_decision(legacy, "minebrain-test", "run-test-001", 1, decision)
        legacy.execute("ALTER TABLE decisions DROP COLUMN policy_context_json")
        legacy.execute("PRAGMA user_version = 6")
        legacy.close()

        upgraded = open_database(legacy_path)
        try:
            self.assertEqual(
                upgraded.execute("PRAGMA user_version").fetchone()[0],
                SCHEMA_VERSION,
            )
            columns = {
                row["name"] for row in upgraded.execute("PRAGMA table_info(decisions)")
            }
            self.assertIn("policy_context_json", columns)
            row = upgraded.execute(
                "SELECT action_name, policy_context_json FROM decisions"
            ).fetchone()
            self.assertEqual(row["action_name"], "forward")
            self.assertEqual(row["policy_context_json"], "{}")
        finally:
            upgraded.close()

    def test_rejects_unsupported_protocol(self) -> None:
        message = self.make_message("event", 1, {"event_type": "spawned"})
        message["protocol_version"] = 999
        with self.assertRaises(ValueError):
            record_message(self.connection, message)


if __name__ == "__main__":
    unittest.main()
