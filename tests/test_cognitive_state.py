"""Tests for versioned per-agent cognitive-state persistence."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from brain.motivation import IntrinsicMotivationState
from brain.world_model import TransitionOutcomeModel
from memory.cognitive_state import (
    CognitiveStateConflict,
    initialize_cognitive_state_schema,
    load_cognitive_state,
    load_intrinsic_motivation_state,
    load_world_model_state,
    save_cognitive_state,
    save_intrinsic_motivation_state,
    save_world_model_state,
)
from memory.store import open_database, record_message


class CognitiveStatePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "cognitive-state.sqlite3")
        self.create_agent("agent-one")
        self.create_agent("agent-two")

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def create_agent(self, agent_id):
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": agent_id,
                "run_id": "bootstrap",
                "sequence": 1,
                "sent_at_ms": 1798000000000,
                "payload": {"health": 20, "hunger": 20, "nearby_entities": []},
            },
        )

    def test_world_model_state_round_trips(self):
        model = TransitionOutcomeModel(minimum_context_samples=1)
        observation = {
            "dimension": "overworld",
            "biome": "plains",
            "health": 20,
            "hunger": 20,
            "nearby_entities": [],
            "position": {"x": 0.0, "z": 0.0},
        }
        model.observe_transition(
            observation,
            "wait",
            {**observation, "position": {"x": 1.0, "z": 0.0}},
            reward=1.5,
        )
        saved = save_world_model_state(self.connection, "agent-one", model)
        loaded = load_world_model_state(self.connection, "agent-one")
        self.assertEqual(saved["revision"], 1)
        self.assertIsNotNone(loaded)
        restored, revision = loaded
        self.assertEqual(revision, 1)
        self.assertEqual(
            restored.predict(observation, "wait"),
            model.predict(observation, "wait"),
        )

    def test_motivation_state_round_trips(self):
        state = IntrinsicMotivationState()
        observation = {
            "dimension": "overworld",
            "biome": "forest",
            "health": 12,
            "hunger": 8,
            "nearby_entities": [],
        }
        state.observe(observation)
        state.observe_prediction(
            {"reward": 0.0},
            {"reward": 1.0},
        )
        save_intrinsic_motivation_state(self.connection, "agent-one", state)
        loaded = load_intrinsic_motivation_state(self.connection, "agent-one")
        self.assertIsNotNone(loaded)
        restored, revision = loaded
        self.assertEqual(revision, 1)
        self.assertEqual(restored.state_dict(), state.state_dict())

    def test_stale_revision_cannot_overwrite_newer_state(self):
        state_a = {"version": 1, "config": {"source": "a"}}
        state_b = {"version": 1, "config": {"source": "b"}}
        first = save_cognitive_state(
            self.connection, "agent-one", "transition_outcome_model", state_a
        )
        self.assertEqual(first["revision"], 1)
        second = save_cognitive_state(
            self.connection,
            "agent-one",
            "transition_outcome_model",
            state_b,
            expected_revision=1,
        )
        self.assertEqual(second["revision"], 2)
        with self.assertRaises(CognitiveStateConflict):
            save_cognitive_state(
                self.connection,
                "agent-one",
                "transition_outcome_model",
                state_a,
                expected_revision=1,
            )
        stored = load_cognitive_state(
            self.connection, "agent-one", "transition_outcome_model"
        )
        self.assertEqual(stored["state"]["config"]["source"], "b")
        self.assertEqual(stored["revision"], 2)

    def test_state_is_isolated_by_agent_and_subsystem(self):
        one = {"version": 1, "config": {"source": "one"}}
        two = {"version": 1, "config": {"source": "two"}}
        save_cognitive_state(
            self.connection, "agent-one", "transition_outcome_model", one
        )
        save_cognitive_state(
            self.connection, "agent-two", "transition_outcome_model", two
        )
        self.assertEqual(
            load_cognitive_state(
                self.connection, "agent-one", "transition_outcome_model"
            )["state"],
            one,
        )
        self.assertEqual(
            load_cognitive_state(
                self.connection, "agent-two", "transition_outcome_model"
            )["state"],
            two,
        )

    def test_unknown_or_mismatched_versions_are_rejected(self):
        with self.assertRaises(ValueError):
            save_cognitive_state(
                self.connection,
                "agent-one",
                "unknown_subsystem",
                {"version": 1},
            )
        with self.assertRaises(ValueError):
            save_cognitive_state(
                self.connection,
                "agent-one",
                "transition_outcome_model",
                {"version": 2},
            )

    def test_schema_is_additive_and_does_not_bump_user_version(self):
        before = self.connection.execute("PRAGMA user_version").fetchone()[0]
        initialize_cognitive_state_schema(self.connection)
        initialize_cognitive_state_schema(self.connection)
        after = self.connection.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(self.connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_stale_revision_on_missing_snapshot_is_rejected(self):
        with self.assertRaises(CognitiveStateConflict):
            save_cognitive_state(
                self.connection,
                "agent-one",
                "transition_outcome_model",
                {"version": 1},
                expected_revision=1,
            )


if __name__ == "__main__":
    unittest.main()
