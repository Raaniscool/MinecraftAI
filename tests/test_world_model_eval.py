"""Tests for read-only chronological evaluation of the outcome model."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path

from memory.store import open_database, record_message
from memory.world_model_eval import (
    _decode_record,
    evaluate_transition_model,
    _load_transition_samples,
)


BASE_TIME = 1_798_000_000_000


class WorldModelEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "evaluation.sqlite3")
        self.agent_id = "evaluation-agent"

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def add_transition(
        self, index: int, *, override: bool = False,
        override_after_attempt: bool = False,
        action_success: bool | None = True,
        action_attempted: bool = True,
    ) -> None:
        run_id = f"run-{index:03d}"
        previous = {
            "health": 20.0,
            "hunger": 18.0,
            "dimension": "overworld",
            "biome": "plains",
            "nearby_entities": [{"entity_type_id": 731}],
            "position": {"x": float(index), "y": 64.0, "z": 0.0},
        }
        current = {
            **previous,
            "health": 19.0 + (index % 2) * 0.1,
            "hunger": 17.0,
            "position": {"x": float(index) + 1.0, "y": 64.0, "z": 0.0},
        }
        for sequence, payload in ((1, previous), (2, current)):
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "observation",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": sequence,
                    "sent_at_ms": BASE_TIME + index * 10000 + sequence,
                    "payload": payload,
                },
            )
        if override and override_after_attempt:
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "event",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": 3,
                    "sent_at_ms": BASE_TIME + index * 10000 + 3,
                    "payload": {
                        "event_type": "neural_action_attempted",
                        "source": "neural_policy",
                        "action_name": "move_forward",
                        "attempted": True,
                        "observation_sequence": 1,
                    },
                },
            )
        elif override:
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "event",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": 3,
                    "sent_at_ms": BASE_TIME + index * 10000 + 3,
                    "payload": {
                        "event_type": "control_override",
                        "observation_sequence": 1,
                    },
                },
            )
        elif action_success is not None:
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "event",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": 3,
                    "sent_at_ms": BASE_TIME + index * 10000 + 3,
                    "payload": {
                        "event_type": "neural_action_outcome",
                        "source": "neural_policy",
                        "action_name": "move_forward",
                        "attempted": action_attempted,
                        "success": action_success,
                        "observation_sequence": 1,
                    },
                },
            )
        if override and override_after_attempt:
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "event",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": 4,
                    "sent_at_ms": BASE_TIME + index * 10000 + 4,
                    "payload": {
                        "event_type": "control_override",
                        "observation_sequence": 1,
                    },
                },
            )
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, 2, 0, 'move_forward', '{}', -0.5, 0.1, ?, ?, 0, ?)
            """,
            (
                self.agent_id,
                run_id,
                0.25 + (index % 3) * 0.05,
                json.dumps({"health_loss": -1.0, "hunger_loss": -1.0}),
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.commit()

    def test_chronological_split_and_predictions_are_reported(self):
        for index in range(22):
            self.add_transition(index)
        report = evaluate_transition_model(self.connection, self.agent_id)
        self.assertEqual(report["usable_transitions"], 22)
        self.assertEqual(report["training_transitions"], 15)
        self.assertEqual(report["evaluation_transitions"], 7)
        self.assertEqual(report["split_mode"], "whole_run_holdout")
        self.assertEqual(report["available_runs"], 22)
        self.assertEqual(report["training_runs"], 15)
        self.assertEqual(report["evaluation_runs"], 7)
        self.assertGreater(report["contextual_predictions"], 0)
        self.assertEqual(report["global_baseline_predictions"], 7)
        self.assertIn("chronological_70_percent", report["evaluation_method"])

    def test_logged_overridden_actions_are_excluded(self):
        for index in range(20):
            self.add_transition(index, override=(index in (2, 7, 12)))
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(len(samples), 17)
        self.assertEqual(excluded, 3)
        self.assertEqual(invalid, 0)

    def test_pre_and_post_dispatch_overrides_are_both_censored_from_predictor(self):
        self.add_transition(1, override=True)
        self.add_transition(2, override=True, override_after_attempt=True)
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(samples, [])
        self.assertEqual(excluded, 2)
        self.assertEqual(invalid, 0)

    def test_failed_attempts_are_learned_but_unattempted_and_unconfirmed_are_excluded(self):
        self.add_transition(1, action_success=True)
        self.add_transition(2, action_success=False, action_attempted=True)
        self.add_transition(3, action_success=False, action_attempted=False)
        self.add_transition(4, action_success=None)
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(len(samples), 2)
        self.assertEqual(excluded, 2)
        self.assertEqual(invalid, 0)

    def test_action_applied_failed_but_attempted_action_is_included(self):
        run_id = "direct-failed-attempt-run"
        previous = {
            "health": 20.0, "hunger": 20.0, "position": {"x": 0.0, "y": 64.0, "z": 0.0},
        }
        current = {
            "health": 18.0, "hunger": 20.0, "position": {"x": 0.5, "y": 64.0, "z": 0.0},
        }
        for sequence, payload in ((1, previous), (2, current)):
            record_message(self.connection, {
                "protocol_version": 1, "message_type": "observation",
                "agent_id": self.agent_id, "run_id": run_id,
                "sequence": sequence, "sent_at_ms": BASE_TIME + sequence + 100,
                "payload": payload,
            })
        record_message(self.connection, {
            "protocol_version": 1, "message_type": "event",
            "agent_id": self.agent_id, "run_id": run_id,
            "sequence": 3, "sent_at_ms": BASE_TIME + 103,
            "payload": {
                "event_type": "action_applied", "source": "neural_policy",
                "action_name": "move_forward",
                "policy_action_name": "move_forward", "safety_overridden": False,
                "attempted": True, "success": False,
                "observation_sequence": 1,
            },
        })
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, 2, 0, 'move_forward', '{}', -0.5, 0.1, -1.0, '{}', 0, ?)
            """,
            (self.agent_id, run_id, "2026-12-25T00:00:00.000+00:00"),
        )
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["reward"], -1.0)
        self.assertEqual((excluded, invalid), (0, 0))

    def test_immediate_attempt_marker_is_sufficient_when_outcome_event_is_delayed_or_missing(self):
        self.add_transition(1, action_success=None)
        record_message(self.connection, {
            "protocol_version": 1, "message_type": "event",
            "agent_id": self.agent_id, "run_id": "run-001",
            "sequence": 3, "sent_at_ms": BASE_TIME + 3,
            "payload": {
                "event_type": "neural_action_attempted",
                "source": "neural_policy",
                "action_name": "move_forward",
                "attempted": True,
                "observation_sequence": 1,
            },
        })
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(len(samples), 1)
        self.assertEqual(excluded, 0)
        self.assertEqual(invalid, 0)

    def test_action_applied_success_telemetry_is_accepted(self):
        run_id = "direct-action-run"
        previous = {
            "health": 20.0, "hunger": 20.0, "position": {"x": 0.0, "y": 64.0, "z": 0.0},
        }
        current = {
            "health": 20.0, "hunger": 20.0, "position": {"x": 1.0, "y": 64.0, "z": 0.0},
        }
        for sequence, payload in ((1, previous), (2, current)):
            record_message(self.connection, {
                "protocol_version": 1, "message_type": "observation",
                "agent_id": self.agent_id, "run_id": run_id,
                "sequence": sequence, "sent_at_ms": BASE_TIME + sequence,
                "payload": payload,
            })
        record_message(self.connection, {
            "protocol_version": 1, "message_type": "event",
            "agent_id": self.agent_id, "run_id": run_id,
            "sequence": 3, "sent_at_ms": BASE_TIME + 3,
            "payload": {
                "event_type": "action_applied", "source": "neural_policy",
                "action_name": "move_forward",
                "policy_action_name": "move_forward", "safety_overridden": False,
                "attempted": True, "success": True,
                "observation_sequence": 1,
            },
        })
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, 2, 0, 'move_forward', '{}', -0.5, 0.1, 0.5, '{}', 0, ?)
            """,
            (self.agent_id, run_id, "2026-12-25T00:00:00.000+00:00"),
        )
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual(len(samples), 1)
        self.assertEqual((excluded, invalid), (0, 0))

    def test_evaluation_does_not_mutate_database(self):
        for index in range(15):
            self.add_transition(index)
        before_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        before_transitions = self.connection.execute(
            "SELECT COUNT(*) FROM transitions"
        ).fetchone()[0]
        before_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        evaluate_transition_model(self.connection, self.agent_id)
        after_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        after_transitions = self.connection.execute(
            "SELECT COUNT(*) FROM transitions"
        ).fetchone()[0]
        after_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertEqual(before_records, after_records)
        self.assertEqual(before_transitions, after_transitions)
        self.assertEqual(before_tables, after_tables)

    def test_compressed_decoder_does_not_require_plain_json_payload(self):
        payload = {
            "health": 15.0,
            "hunger": 12.0,
            "biome": "plains",
            "nearby_entities": [],
        }
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        compressed = zlib.compress(encoded, level=6)
        decoded = _decode_record(None, "zlib-json-v1", compressed)
        self.assertEqual(decoded, payload)

    def test_evaluator_loads_compressed_only_observation_rows(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            connection.executescript("""
                CREATE TABLE records (
                    record_id INTEGER PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    message_type TEXT NOT NULL,
                    payload_json TEXT,
                    payload_zlib BLOB,
                    payload_codec TEXT
                );
                CREATE TABLE transitions (
                    transition_id INTEGER PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    observation_sequence INTEGER NOT NULL,
                    next_observation_sequence INTEGER,
                    action_name TEXT NOT NULL,
                    reward REAL NOT NULL,
                    reward_components_json TEXT NOT NULL,
                    done INTEGER NOT NULL
                );
            """)
            before = {
                "health": 20.0, "hunger": 18.0,
                "dimension": "overworld", "biome": "plains",
                "nearby_entities": [],
                "position": {"x": 0.0, "y": 64.0, "z": 0.0},
            }
            after = {
                **before,
                "health": 19.0,
                "hunger": 17.0,
                "position": {"x": 1.0, "y": 64.0, "z": 0.0},
            }
            for record_id, sequence, payload in (
                (1, 1, before),
                (2, 2, after),
            ):
                connection.execute(
                    """
                    INSERT INTO records(
                        record_id, agent_id, run_id, sequence, message_type,
                        payload_json, payload_zlib, payload_codec
                    ) VALUES (?, ?, ?, ?, 'observation', NULL, ?, 'zlib-json-v1')
                    """,
                    (
                        record_id, "compressed-only-agent", "compressed-only-run",
                        sequence,
                        zlib.compress(
                            json.dumps(payload, separators=(",", ":")).encode("utf-8")
                        ),
                    ),
                )
            attempt_event = {
                "event_type": "neural_action_attempted",
                "source": "neural_policy",
                "action_name": "move_forward",
                "attempted": True,
                "observation_sequence": 1,
            }
            connection.execute(
                """
                INSERT INTO records(
                    record_id, agent_id, run_id, sequence, message_type,
                    payload_json, payload_zlib, payload_codec
                ) VALUES (3, 'compressed-only-agent', 'compressed-only-run',
                          3, 'event', ?, NULL, NULL)
                """,
                (json.dumps(attempt_event),),
            )
            connection.execute(
                """
                INSERT INTO transitions(
                    transition_id, agent_id, run_id, observation_sequence,
                    next_observation_sequence, action_name, reward,
                    reward_components_json, done
                ) VALUES (1, 'compressed-only-agent', 'compressed-only-run',
                          1, 2, 'move_forward', 0.75, '{}', 0)
                """
            )
            connection.commit()

            samples, excluded, invalid = _load_transition_samples(
                connection, "compressed-only-agent"
            )
            self.assertEqual(len(samples), 1)
            self.assertEqual(samples[0]["previous"], before)
            self.assertEqual(samples[0]["current"], after)
            self.assertEqual(excluded, 0)
            self.assertEqual(invalid, 0)
        finally:
            connection.close()

    def test_evaluator_reads_compressed_record_payloads(self):
        for index in range(14):
            self.add_transition(index)
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_zlib BLOB")
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_codec TEXT")
        rows = self.connection.execute(
            "SELECT record_id, payload_json FROM records"
        ).fetchall()
        for row in rows:
            compressed = zlib.compress(row["payload_json"].encode("utf-8"), level=6)
            self.connection.execute(
                """
                UPDATE records
                SET payload_json = '{}', payload_zlib = ?, payload_codec = 'zlib-json-v1'
                WHERE record_id = ?
                """,
                (compressed, row["record_id"]),
            )
        self.connection.commit()
        report = evaluate_transition_model(self.connection, self.agent_id)
        self.assertEqual(report["usable_transitions"], 14)
        self.assertEqual(report["invalid_or_unpaired_transitions"], 0)

    def test_terminal_death_without_next_observation_has_no_fabricated_movement(self):
        run_id = "terminal-death-run"
        payload = {
            "health": 0.0,
            "hunger": 10.0,
            "dimension": "overworld",
            "biome": "plains",
            "position": {"x": 1.0, "y": 64.0, "z": 1.0},
            "nearby_entities": [],
        }
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": self.agent_id,
                "run_id": run_id,
                "sequence": 1,
                "sent_at_ms": BASE_TIME,
                "payload": payload,
            },
        )
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "event",
                "agent_id": self.agent_id,
                "run_id": run_id,
                "sequence": 2,
                "sent_at_ms": BASE_TIME + 1,
                "payload": {
                    "event_type": "neural_action_outcome",
                    "source": "neural_policy",
                    "action_name": "wait",
                    "success": True,
                    "observation_sequence": 1,
                },
            },
        )
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, NULL, 0, 'wait', '{}', -0.5, 0.1, -8.0,
                      ?, 1, '2026-12-25T00:00:00.000+00:00')
            """,
            (self.agent_id, run_id, json.dumps({"death": -8.0})),
        )
        self.connection.commit()
        samples, excluded, invalid = _load_transition_samples(
            self.connection, self.agent_id
        )
        self.assertEqual((excluded, invalid), (0, 0))
        self.assertEqual(len(samples), 1)
        self.assertIsNone(samples[0]["current"].get("position"))

    def test_invalid_fraction_and_agent_id_are_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_transition_model(self.connection, "", train_fraction=0.7)
        with self.assertRaises(ValueError):
            evaluate_transition_model(self.connection, self.agent_id, train_fraction=1.0)


if __name__ == "__main__":
    unittest.main()
