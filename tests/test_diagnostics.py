from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from memory.diagnostics import export_diagnostics

SCHEMA = """
CREATE TABLE agents (agent_id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE runs (
    agent_id TEXT NOT NULL, run_id TEXT NOT NULL, started_at TEXT NOT NULL,
    ended_at TEXT, status TEXT NOT NULL, PRIMARY KEY (agent_id, run_id)
);
CREATE TABLE records (
    record_id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL,
    run_id TEXT NOT NULL, sequence INTEGER NOT NULL, message_type TEXT NOT NULL,
    sent_at_ms INTEGER NOT NULL, recorded_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL,
    run_id TEXT NOT NULL, observation_sequence INTEGER NOT NULL, action_name TEXT NOT NULL,
    action_parameters_json TEXT NOT NULL, duration_ticks INTEGER NOT NULL,
    value_estimate REAL NOT NULL, probabilities_json TEXT NOT NULL,
    policy_context_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE transitions (
    transition_id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL,
    run_id TEXT NOT NULL, observation_sequence INTEGER NOT NULL,
    next_observation_sequence INTEGER, action_index INTEGER NOT NULL,
    action_name TEXT NOT NULL, action_parameters_json TEXT NOT NULL,
    old_log_probability REAL NOT NULL, value_estimate REAL NOT NULL, reward REAL NOT NULL,
    reward_components_json TEXT NOT NULL, done INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE training_updates (
    training_update_id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL,
    run_id TEXT NOT NULL, update_count INTEGER NOT NULL, total_timesteps INTEGER NOT NULL,
    batch_size INTEGER NOT NULL, policy_loss REAL NOT NULL, value_loss REAL NOT NULL,
    entropy REAL NOT NULL, approx_kl REAL NOT NULL, clip_fraction REAL NOT NULL,
    reward_mean REAL NOT NULL, reward_sum REAL NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE entity_associations (
    agent_id TEXT NOT NULL, entity_type_id INTEGER NOT NULL, observations INTEGER NOT NULL,
    harm_count INTEGER NOT NULL, health_loss_total REAL NOT NULL, death_count INTEGER NOT NULL,
    last_seen_ms INTEGER NOT NULL
);
"""


class DiagnosticExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "memory.sqlite3"
        self.output = self.root / "exports"
        self.connection = sqlite3.connect(self.database)
        self.connection.executescript(SCHEMA)
        self._seed_run("minebrain-001", "run-current", 2000, "2026-12-31T00:00:02+00:00")
        self._seed_run("minebrain-001", "run-older", 1000, "2026-12-31T00:00:01+00:00")
        self._seed_run("other-agent", "other-run", 3000, "2026-12-31T00:00:03+00:00")
        self.connection.commit()
        self.connection.close()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _seed_run(self, agent_id: str, run_id: str, timestamp: int, started_at: str) -> None:
        self.connection.execute(
            "INSERT OR IGNORE INTO agents VALUES (?, ?)",
            (agent_id, "2026-12-31T00:00:00+00:00"),
        )
        self.connection.execute(
            "INSERT INTO runs VALUES (?, ?, ?, NULL, 'active')",
            (agent_id, run_id, started_at),
        )
        observation = {
            "observation_number": 1, "health": 20,
            "environment": {"is_in_water": False, "is_underwater": False, "fluid_sample_coverage": 1.0},
            "status_effects": [], "recent_damage_sources": [],
        }
        self.connection.execute(
            "INSERT INTO records(agent_id,run_id,sequence,message_type,sent_at_ms,recorded_at,payload_json) "
            "VALUES (?, ?, 1, 'observation', ?, ?, ?)",
            (agent_id, run_id, timestamp, started_at, json.dumps(observation)),
        )
        self.connection.execute(
            "INSERT INTO records(agent_id,run_id,sequence,message_type,sent_at_ms,recorded_at,payload_json) "
            "VALUES (?, ?, 2, 'event', ?, ?, ?)",
            (agent_id, run_id, timestamp + 1000, started_at, json.dumps({
                "event_type": "policy_action", "action_name": "investigate", "success": True,
            })),
        )
        self.connection.execute(
            "INSERT INTO decisions VALUES (NULL, ?, ?, 1, 'investigate', '{}', 1, 0.25, '[1.0]', ?, ?)",
            (agent_id, run_id, '{"encoder_schema_version":10}', started_at),
        )
        self.connection.execute(
            "INSERT INTO transitions VALUES (NULL, ?, ?, 1, NULL, 0, 'investigate', '{}', -0.2, 0.25, 0.5, ?, 1, ?)",
            (agent_id, run_id, '{"exploration":0.5}', started_at),
        )
        self.connection.execute(
            "INSERT INTO training_updates VALUES (NULL, ?, ?, 1, 32, 32, 0.1, 0.2, 0.3, "
            "0.01, 0.05, 0.4, 12.8, ?)",
            (agent_id, run_id, started_at),
        )
        entity_type_id = 50 if timestamp == 2000 else 51 if timestamp == 1000 else 60
        self.connection.execute(
            "INSERT INTO entity_associations VALUES (?, ?, 2, 1, 1.5, 0, ?)",
            (agent_id, entity_type_id, timestamp),
        )

    def test_exports_full_run_records_and_agent_memory(self) -> None:
        path = export_diagnostics(
            self.database, agent_id="minebrain-001", run_id="run-current", output_dir=self.output
        )
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            self.assertTrue({
                "README.txt", "summary.md", "manifest.json", "schema.sql", "runs.jsonl",
                "observations.jsonl", "events.jsonl", "decisions.jsonl", "transitions.jsonl",
                "training_updates.jsonl", "tables/entity_associations.jsonl",
            }.issubset(names))
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["agent_id"], "minebrain-001")
            self.assertEqual([r["run_id"] for r in manifest["selected_runs"]], ["run-current"])
            self.assertEqual(manifest["counts"]["observations"], 1)
            self.assertEqual(manifest["counts"]["events"], 1)
            self.assertEqual(manifest["counts"]["decisions"], 1)
            self.assertEqual(manifest["counts"]["transitions"], 1)
            self.assertEqual(manifest["counts"]["training_updates"], 1)
            self.assertEqual(manifest["fluid_field_observation_counts"]["is_in_water"], 1)
            observation = json.loads(archive.read("observations.jsonl").decode().strip())
            self.assertFalse(observation["payload"]["environment"]["is_in_water"])
            decision = json.loads(archive.read("decisions.jsonl").decode().strip())
            self.assertEqual(decision["policy_context"]["encoder_schema_version"], 10)
            associations = [
                json.loads(line)
                for line in archive.read("tables/entity_associations.jsonl").decode().splitlines()
            ]
            # Entity associations are agent-wide memory, so both runs for this
            # agent are included. The other agent's row must not leak into export.
            self.assertEqual({row["entity_type_id"] for row in associations}, {50, 51})

    def test_defaults_to_latest_run_and_does_not_leak_other_agents(self) -> None:
        path = export_diagnostics(self.database, agent_id="minebrain-001", output_dir=self.output)
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual([r["run_id"] for r in manifest["selected_runs"]], ["run-current"])
            observation = json.loads(archive.read("observations.jsonl").decode().strip())
            self.assertEqual(observation["agent_id"], "minebrain-001")
            self.assertEqual(observation["run_id"], "run-current")

    def test_all_runs_exports_all_runs_for_one_agent_only(self) -> None:
        path = export_diagnostics(
            self.database, agent_id="minebrain-001", all_runs=True, output_dir=self.output
        )
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual({r["run_id"] for r in manifest["selected_runs"]}, {"run-current", "run-older"})
            self.assertEqual(manifest["counts"]["observations"], 2)

    def test_export_does_not_modify_database(self) -> None:
        before = self.database.stat().st_mtime_ns
        export_diagnostics(
            self.database, agent_id="minebrain-001", run_id="run-current", output_dir=self.output
        )
        self.assertEqual(before, self.database.stat().st_mtime_ns)
        check = sqlite3.connect(self.database)
        self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], 0)
        check.close()


if __name__ == "__main__":
    unittest.main()
