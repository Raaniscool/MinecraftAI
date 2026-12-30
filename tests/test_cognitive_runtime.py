
"""Tests for the live cognitive runtime lifecycle."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from brain.cognitive_runtime import (
    CognitiveRuntime,
    WORLD_MODEL_PERSIST_EVERY_TRANSITIONS,
)
from memory.cognitive_state import load_intrinsic_motivation_state, load_world_model_state
from memory.store import open_database, record_message


def observation(
    *, health: float = 20.0, hunger: float = 20.0,
    x: float = 0.0, biome: str = "plains",
) -> dict:
    return {
        "dimension": "overworld", "biome": biome, "health": health,
        "hunger": hunger, "position": {"x": x, "y": 64.0, "z": 0.0},
        "nearby_entities": [{"entity_type_id": 731}],
    }


class CognitiveRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "runtime.sqlite3")
        record_message(self.connection, {
            "protocol_version": 1, "message_type": "observation",
            "agent_id": "runtime-agent", "run_id": "bootstrap",
            "sequence": 1, "sent_at_ms": 1798000000000, "payload": observation(),
        })

    def tearDown(self) -> None:
        self.connection.close()
        self.temp_dir.cleanup()

    def test_observation_signals_are_persisted_and_reloaded(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        signals = runtime.observe(self.connection, observation(health=5.0, hunger=3.0))
        self.assertEqual(signals["health_need"], 0.75)
        self.assertEqual(signals["hunger_need"], 0.85)
        loaded = load_intrinsic_motivation_state(self.connection, "runtime-agent")
        self.assertIsNotNone(loaded)
        restored, revision = loaded
        self.assertEqual(revision, 1)
        next_signals = restored.observe(observation(health=5.0, hunger=3.0))
        self.assertAlmostEqual(next_signals["context_novelty"], 1.0 / (2.0 ** 0.5), places=5)

    def test_unexecuted_policy_action_is_excluded(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        result = runtime.complete_transition(
            self.connection, observation(), "move_forward", observation(x=2.0),
            reward=1.0, policy_action_attempted=False,
        )
        self.assertFalse(result["world_model_updated"])
        self.assertIsNone(load_world_model_state(self.connection, "runtime-agent"))

    def test_executed_outcomes_persist_across_runtime_restarts(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        for index in range(4):
            result = runtime.complete_transition(
                self.connection, observation(), "move_forward",
                observation(health=19.0, hunger=19.0, x=float(index + 1)),
                reward=0.5, policy_action_attempted=True,
            )
            self.assertTrue(result["world_model_updated"])
        self.assertTrue(runtime._world_model_dirty)
        runtime.flush(self.connection)
        restored = CognitiveRuntime(self.connection, "runtime-agent")
        prediction = restored.predict(observation(), "move_forward")
        self.assertIsNotNone(prediction)
        self.assertEqual(prediction["support"], 4)
        self.assertAlmostEqual(prediction["expected_reward"], 0.5)

    def test_world_model_snapshots_are_batched_and_flushed_at_threshold(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        runtime.complete_transition(
            self.connection, observation(), "wait", observation(x=1.0),
            reward=0.25, policy_action_attempted=True,
        )
        initial = load_world_model_state(self.connection, "runtime-agent")
        self.assertEqual(initial[1], 1)

        for index in range(WORLD_MODEL_PERSIST_EVERY_TRANSITIONS - 1):
            runtime.complete_transition(
                self.connection, observation(), "wait",
                observation(x=float(index + 2)),
                reward=0.25, policy_action_attempted=True,
            )
        still_initial = load_world_model_state(self.connection, "runtime-agent")
        self.assertEqual(still_initial[1], 1)

        runtime.complete_transition(
            self.connection, observation(), "wait", observation(x=100.0),
            reward=0.25, policy_action_attempted=True,
        )
        updated = load_world_model_state(self.connection, "runtime-agent")
        self.assertEqual(updated[1], 2)

    def test_prediction_error_is_updated_only_after_confirmed_execution(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        for _ in range(4):
            runtime.complete_transition(
                self.connection, observation(), "wait", observation(),
                reward=1.0, policy_action_attempted=True,
            )
        prediction = runtime.predict(observation(), "wait")
        self.assertIsNotNone(prediction)
        failed = runtime.complete_transition(
            self.connection, observation(), "wait", observation(health=10.0),
            reward=-5.0, policy_action_attempted=False, prediction=prediction,
        )
        self.assertFalse(failed["prediction_used"])
        executed = runtime.complete_transition(
            self.connection, observation(), "wait", observation(health=10.0),
            reward=-5.0, policy_action_attempted=True, prediction=prediction,
        )
        self.assertTrue(executed["prediction_used"])
        self.assertIsNotNone(executed["prediction_error"])
        self.assertGreaterEqual(executed["prediction_error"], 0.0)

    def test_concurrent_agent_updates_are_serialized_and_persisted(self):
        from concurrent.futures import ThreadPoolExecutor

        database_path = Path(self.temp_dir.name) / "runtime.sqlite3"
        runtime = CognitiveRuntime(self.connection, "runtime-agent")

        def update(index: int) -> None:
            connection = open_database(database_path)
            try:
                runtime.complete_transition(
                    connection,
                    observation(),
                    "wait",
                    observation(x=float(index + 1)),
                    reward=0.25,
                    policy_action_attempted=True,
                )
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=6) as executor:
            list(executor.map(update, range(24)))
        runtime.flush(self.connection)

        restored = CognitiveRuntime(self.connection, "runtime-agent")
        prediction = restored.predict(observation(), "wait")
        self.assertIsNotNone(prediction)
        self.assertEqual(prediction["support"], 24)

    def test_death_is_counted_only_when_explicitly_observed(self):
        runtime = CognitiveRuntime(self.connection, "runtime-agent")
        runtime.complete_transition(
            self.connection, observation(), "wait", {},
            reward=-8.0, policy_action_attempted=True, death_observed=False,
        )
        bucket = runtime.world_model._by_action["wait"]
        self.assertEqual(bucket.death_count, 0)
        self.assertEqual(bucket.health_delta.count, 0)
        self.assertEqual(bucket.hunger_delta.count, 0)
        self.assertEqual(bucket.movement_distance.count, 0)

        runtime.complete_transition(
            self.connection, observation(), "wait", {},
            reward=-8.0, policy_action_attempted=True, death_observed=True,
        )
        bucket = runtime.world_model._by_action["wait"]
        self.assertEqual(bucket.death_count, 1)
        self.assertEqual(bucket.health_delta.count, 0)
        self.assertEqual(bucket.hunger_delta.count, 0)
        self.assertEqual(bucket.movement_distance.count, 0)


if __name__ == "__main__":
    unittest.main()
