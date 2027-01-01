from __future__ import annotations

import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from brain.actions import ACTION_NAMES
from memory.movement_trial import (
    _directional_probability_mass,
    export_run,
    open_readonly_database,
)


class MovementTrialExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database_path = self.root / "movement.sqlite3"
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.executescript(
            """
            CREATE TABLE records (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                message_type TEXT NOT NULL,
                sent_at_ms INTEGER NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE decisions (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                action_name TEXT NOT NULL,
                action_parameters_json TEXT NOT NULL,
                duration_ticks INTEGER NOT NULL,
                value_estimate REAL NOT NULL,
                probabilities_json TEXT NOT NULL,
                policy_context_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE transitions (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                observation_sequence INTEGER NOT NULL,
                next_observation_sequence INTEGER,
                action_name TEXT NOT NULL,
                action_parameters_json TEXT NOT NULL,
                reward REAL NOT NULL,
                reward_components_json TEXT NOT NULL,
                done INTEGER NOT NULL
            );
            """
        )
        observation = {
            "timestamp": "2026-12-31T20:00:00.000Z",
            "position": {"x": 10.0, "y": 64.0, "z": -3.0},
            "orientation": {"yaw": 0.0, "pitch": 0.0},
            "velocity": {"x": 0.0, "y": 0.0, "z": -0.2},
            "health": 20.0,
            "hunger": 18.0,
            "on_ground": True,
            "environment": {"dimension": "overworld", "time_of_day": 6000, "weather": "clear"},
            "curiosity": {"novelty_score": 2.5, "new_entity_types": ["zombie"], "open_question_count": 1},
            "block_autonomy": {"candidates": [{"name": "oak_log", "distance": 3.0}]},
            "recent_damage_sources": [],
            "status_effects": [],
            "nearby_entities": [{
                "entity_id": 77,
                "name": "zombie",
                "type": "hostile",
                "entity_type_id": 32,
                "position": {"x": 10.0, "y": 64.0, "z": 2.0},
                "distance": 5.0,
            }],
            "navigation": {
                "paths": {"forward": {"status": "clear"}},
                "entity_count": 1,
                "pathfinder_active": False,
                "movement_controller": {"owner": "neural_policy"},
            },
        }
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)",
            ("agent-test", "run-test", 1, "observation", 1000, json.dumps(observation)),
        )
        event = {
            "event_type": "policy_movement_stalled",
            "action_name": "sprint_jump",
            "observation_sequence": 1,
            "timestamp": "2026-12-31T20:00:01.000Z",
        }
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)",
            ("agent-test", "run-test", 2, "event", 1500, json.dumps(event)),
        )
        second_observation = dict(observation)
        second_observation["timestamp"] = "2026-12-31T20:00:01.000Z"
        second_observation["position"] = {"x": 10.3, "y": 64.0, "z": -3.4}
        second_observation["nearby_entities"] = [{
            **observation["nearby_entities"][0],
            "distance": 5.41,
        }]
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)",
            ("agent-test", "run-test", 3, "observation", 2000, json.dumps(second_observation)),
        )
        probabilities = [0.0] * len(ACTION_NAMES)
        probabilities[ACTION_NAMES.index("idle")] = 0.3
        probabilities[ACTION_NAMES.index("sprint_jump")] = 0.7
        connection.execute(
            "INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "agent-test", "run-test", 1, "sprint_jump", "{}",
                8, 0.25, json.dumps(probabilities),
                json.dumps({
                    "encoder_schema_version": 9,
                    "observation_size": 1000,
                    "memory_features": [0.5] * 10,
                    "entity_features": [0.25] * 32,
                }),
            ),
        )
        connection.execute(
            "INSERT INTO transitions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "agent-test", "run-test", 1, 3, "sprint_jump", "{}",
                0.79, json.dumps({"discovery": 1.0, "movement_stall": -0.2, "step_cost": -0.01}), 0,
            ),
        )
        connection.commit()
        connection.close()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_exports_observation_entity_policy_probabilities_and_events(self) -> None:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        output = self.root / "export"
        summary = export_run(connection, "run-test", output, reference_target=(10.0, 2.0))
        connection.close()

        with (output / "observations.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        row = rows[0]
        self.assertEqual(row["nearest_entity_name"], "zombie")
        self.assertEqual(row["nearest_entity_distance"], "5.0")
        self.assertEqual(json.loads(row["environment_json"])["dimension"], "overworld")
        self.assertEqual(json.loads(row["curiosity_json"])["new_entity_types"], ["zombie"])
        raw_observation = json.loads(row["observation_payload_json"])
        self.assertEqual(raw_observation["block_autonomy"]["candidates"][0]["name"], "oak_log")
        self.assertEqual(row["nearby_entity_total_count"], "1")
        self.assertEqual(row["selected_action"], "sprint_jump")
        self.assertAlmostEqual(float(row["nearest_entity_bearing_degrees"]), 180.0)
        self.assertEqual(row["direction_reference"], "nearest_entity")
        self.assertAlmostEqual(float(row["direction_reference_bearing_degrees"]), 180.0)
        self.assertAlmostEqual(float(row["p_direct_horizontal_movement"]), 0.7)
        self.assertAlmostEqual(float(row["p_direct_horizontal_away_from_direction_reference"]), 0.7)
        self.assertAlmostEqual(float(row["p_direct_horizontal_toward_direction_reference"]), 0.0)
        self.assertAlmostEqual(float(row["p_sprint_jump"]), 0.7)
        self.assertAlmostEqual(float(row["p_idle"]), 0.3)
        policy_context = json.loads(row["policy_context_json"])
        self.assertEqual(policy_context["encoder_schema_version"], 9)
        self.assertEqual(len(policy_context["memory_features"]), 10)
        self.assertEqual(len(policy_context["entity_features"]), 32)
        self.assertEqual(row["movement_controller_json"], '{"owner":"neural_policy"}')
        self.assertAlmostEqual(float(rows[1]["horizontal_displacement"]), 0.5)
        self.assertAlmostEqual(float(rows[1]["horizontal_speed_blocks_per_second"]), 0.5)
        self.assertAlmostEqual(float(rows[1]["delta_x"]), 0.3)
        self.assertAlmostEqual(float(rows[1]["delta_z"]), -0.4)

        with (output / "events.csv").open(encoding="utf-8", newline="") as handle:
            events = list(csv.DictReader(handle))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "policy_movement_stalled")
        self.assertEqual(events[0]["observation_sequence"], "1")
        self.assertEqual(summary["policy_movement_stall_events"], 1)
        self.assertEqual(summary["decision_count"], 1)
        self.assertEqual(summary["transition_count"], 1)
        self.assertAlmostEqual(summary["total_transition_reward"], 0.79)
        self.assertAlmostEqual(summary["reward_component_sums"]["discovery"], 1.0)
        self.assertAlmostEqual(summary["reward_component_sums"]["movement_stall"], -0.2)
        with (output / "transitions.csv").open(encoding="utf-8", newline="") as handle:
            transitions = list(csv.DictReader(handle))
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["action_name"], "sprint_jump")
        self.assertEqual(transitions[0]["next_observation_sequence"], "3")

        saved = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["run_id"], "run-test")
        self.assertIn("Entity type IDs are exported", saved["notes"][0])

    def test_exports_legacy_decisions_without_policy_context_column(self) -> None:
        connection = sqlite3.connect(self.database_path)
        connection.execute("ALTER TABLE decisions DROP COLUMN policy_context_json")
        connection.commit()
        output = self.root / "legacy-export"
        export_run(connection, "run-test", output)
        connection.close()

        with (output / "observations.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["policy_context_json"], "{}")

    def test_virtual_reference_target_supports_no_entity_control_trial(self) -> None:
        connection = sqlite3.connect(self.database_path)
        observation = {
            "position": {"x": 10.0, "y": 64.0, "z": -3.0},
            "orientation": {"yaw": 0.0, "pitch": 0.0},
            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
            "nearby_entities": [],
            "navigation": {"entity_count": 0, "pathfinder_active": False},
        }
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)",
            ("agent-test", "run-control", 1, "observation", 1000, json.dumps(observation)),
        )
        probabilities = [0.0] * len(ACTION_NAMES)
        probabilities[ACTION_NAMES.index("idle")] = 0.3
        probabilities[ACTION_NAMES.index("sprint_jump")] = 0.7
        connection.execute(
            "INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "agent-test", "run-control", 1, "sprint_jump", "{}",
                8, 0.25, json.dumps(probabilities), "{}",
            ),
        )
        connection.commit()
        output = self.root / "control-export"
        export_run(connection, "run-control", output, reference_target=(10.0, 2.0))
        connection.close()

        with (output / "observations.csv").open(encoding="utf-8", newline="") as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(row["direction_reference"], "virtual_target")
        self.assertAlmostEqual(float(row["direction_reference_bearing_degrees"]), 180.0)
        self.assertAlmostEqual(float(row["p_direct_horizontal_away_from_direction_reference"]), 0.7)
        self.assertAlmostEqual(float(row["p_direct_horizontal_toward_direction_reference"]), 0.0)

    def test_directional_probability_mass_uses_body_control_mapping(self) -> None:
        probabilities = [0.0] * len(ACTION_NAMES)
        probabilities[ACTION_NAMES.index("idle")] = 0.25
        probabilities[ACTION_NAMES.index("forward")] = 0.25
        probabilities[ACTION_NAMES.index("backward")] = 0.25
        probabilities[ACTION_NAMES.index("sprint_left")] = 0.25

        total, away, toward, lateral = _directional_probability_mass(
            probabilities, 0.0, 0.0, -5.0
        )
        self.assertAlmostEqual(total, 0.75)
        self.assertAlmostEqual(away, 0.25)
        self.assertAlmostEqual(toward, 0.5)
        self.assertAlmostEqual(lateral, 0.0)

        total, away, toward, lateral = _directional_probability_mass(
            probabilities, 0.0, 0.0, 5.0
        )
        self.assertAlmostEqual(total, 0.75)
        self.assertAlmostEqual(away, 0.5)
        self.assertAlmostEqual(toward, 0.25)
        self.assertAlmostEqual(lateral, 0.0)

    def test_requires_agent_id_when_run_id_is_ambiguous(self) -> None:
        connection = sqlite3.connect(self.database_path)
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)",
            ("second-agent", "run-test", 1, "event", 1000, '{"event_type":"run_started"}'),
        )
        connection.commit()
        with self.assertRaisesRegex(ValueError, "multiple agents"):
            export_run(connection, "run-test", self.root / "ambiguous")
        connection.close()

    def test_readonly_connection_rejects_writes(self) -> None:
        connection = open_readonly_database(self.database_path)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM records")
        finally:
            connection.close()

    def test_unknown_run_is_reported_without_creating_output(self) -> None:
        connection = sqlite3.connect(self.database_path)
        output = self.root / "missing"
        with self.assertRaisesRegex(ValueError, "No recorded messages"):
            export_run(connection, "missing-run", output)
        self.assertFalse(output.exists())
        connection.close()


if __name__ == "__main__":
    unittest.main()
