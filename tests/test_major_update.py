"""Tests for the safe major-update maintenance entry point."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from memory.major_update import run_major_update
from memory.store import open_database, record_message


BASE_TIME = 1_798_000_000_000


class MajorUpdateMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "maintenance.sqlite3"
        self.connection = open_database(self.database)
        self.agent_id = "maintenance-agent"
        self.add_episode(1)
        self.add_episode(2)

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def add_episode(self, index: int):
        run_id = f"maintenance-run-{index}"
        payload = {
            "health": 20,
            "hunger": 18,
            "position": {"x": float(index * 20), "y": 64, "z": 0},
            "environment": {
                "dimension": "overworld",
                "biome": "plains",
                "block_below": "minecraft:grass_block",
            },
            "nearby_entities": [
                {"name": "zombie", "type": "mob", "entity_type_id": 54}
            ],
            "inventory": {
                "slots": [
                    {"slot": 9, "item": {"name": "iron_ingot", "count": 2}}
                ]
            },
        }
        next_payload = {**payload, "health": 18, "hunger": 17}
        for sequence, observation in ((1, payload), (2, next_payload)):
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "observation",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": sequence,
                    "sent_at_ms": BASE_TIME + index * 1000 + sequence,
                    "payload": observation,
                },
            )
        cursor = self.connection.execute(
            """
            INSERT INTO important_episodes(
                agent_id, run_id, sequence, salience, surprise, reason_code, created_at
            ) VALUES (?, ?, 1, 0.9, 0.8, 'unexpected_outcome', ?)
            """,
            (
                self.agent_id,
                run_id,
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        memory_id = int(cursor.lastrowid)
        self.connection.execute(
            """
            INSERT OR IGNORE INTO entity_associations(
                agent_id, entity_type_id, observations, harm_count,
                health_loss_total, death_count, last_seen_ms
            ) VALUES (?, 54, 1, 0, 0.0, 0, ?)
            """,
            (self.agent_id, BASE_TIME + index * 1000),
        )
        self.connection.execute(
            """
            INSERT INTO episode_entity_links(memory_id, agent_id, entity_type_id)
            VALUES (?, ?, 54)
            """,
            (memory_id, self.agent_id),
        )
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, 2, 0, 'wait', '{}', -0.5, 0.1, -1.0,
                      ?, 0, ?)
            """,
            (
                self.agent_id,
                run_id,
                json.dumps({"health_loss": -2.0, "hunger_loss": -1.0}),
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.commit()

    def test_default_preview_does_not_create_any_tables_or_rows(self):
        before_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        before_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        report = run_major_update(
            self.database,
            self.agent_id,
            apply=False,
        )
        after_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        after_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        self.assertEqual(report["mode"], "preview")
        self.assertTrue(report["preview"]["read_only"])
        self.assertGreater(report["preview"]["episodic"]["candidate_count"], 0)
        self.assertGreater(report["preview"]["semantic"]["unique_pairs"], 0)
        self.assertEqual(report["write_scope"], [])
        self.assertEqual(before_tables, after_tables)
        self.assertEqual(before_records, after_records)

    def test_apply_only_adds_summaries_and_preserves_raw_records(self):
        report = run_major_update(
            self.database,
            self.agent_id,
            apply=True,
        )
        self.assertEqual(report["mode"], "apply")
        self.assertTrue(report["raw_records_preserved"])
        self.assertTrue(report["raw_transitions_preserved"])
        self.assertGreater(
            report["applied"]["episodic"]["newly_consolidated"],
            0,
        )
        self.assertGreater(
            report["applied"]["semantic"]["new_episode_pair_links"],
            0,
        )
        self.assertEqual(
            report["after"]["counts"]["semantic_episode_scans"], 2
        )
        self.assertIn("semantic_episode_scans", report["write_scope"])
        self.assertEqual(report["causal_claims_created"], 0)
        self.assertEqual(
            self.connection.execute("PRAGMA foreign_key_check").fetchall(),
            [],
        )

    def test_read_only_world_model_evaluation_can_be_added_to_preview(self):
        report = run_major_update(
            self.database,
            self.agent_id,
            apply=False,
            evaluate_world_model=True,
        )
        self.assertIn("world_model_evaluation", report)
        self.assertEqual(report["mode"], "preview")
        self.assertEqual(report["write_scope"], [])
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM records"
            ).fetchone()[0],
            report["after"]["counts"]["records"],
        )

    def test_invalid_database_agent_and_limits_are_rejected(self):
        with self.assertRaises(FileNotFoundError):
            run_major_update(
                Path(self.temp_dir.name) / "missing.sqlite3",
                self.agent_id,
            )
        with self.assertRaises(ValueError):
            run_major_update(self.database, "", apply=False)
        with self.assertRaises(ValueError):
            run_major_update(self.database, self.agent_id, limit=0)

    def test_integrity_failure_refuses_apply(self):
        with self.connection:
            self.connection.execute(
                "PRAGMA ignore_check_constraints = ON"
            )
            self.connection.execute(
                "UPDATE important_episodes SET salience = 3.0 WHERE agent_id = ?",
                (self.agent_id,),
            )
        with self.assertRaises(RuntimeError):
            run_major_update(self.database, self.agent_id, apply=True)


if __name__ == "__main__":
    unittest.main()
