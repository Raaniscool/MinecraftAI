"""Tests for MINEBRAIN's neural policy and PPO learning loop."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import torch

from brain.agent import BrainAgent
from brain.encoder import (
    OBSERVATION_SCHEMA_VERSION,
    OBSERVATION_SIZE,
    encode_observation,
)
from brain.model import ACTION_NAMES, ActorCritic


SAMPLE_OBSERVATION = {
    "position": {"x": 12.0, "y": 64.0, "z": -8.0},
    "health": 18.0,
    "hunger": 17,
    "orientation": {"yaw": 1.2, "pitch": 0.1},
    "velocity": {"x": 0.2, "y": 0.0, "z": -0.1},
    "on_ground": True,
    "environment": {"block_below": "grass_block"},
    "nearby_entities": [{"distance": 3.5}],
}


class BrainTests(unittest.TestCase):
    def test_encoder_returns_fixed_finite_vector(self) -> None:
        encoded = encode_observation(SAMPLE_OBSERVATION)
        self.assertEqual(len(encoded), OBSERVATION_SIZE)
        self.assertEqual(OBSERVATION_SCHEMA_VERSION, 5)
        self.assertTrue(all(math.isfinite(value) for value in encoded))
        self.assertNotEqual(encoded[4], 0.0)
        self.assertNotEqual(encoded[5], 0.0)

    def test_model_output_shapes(self) -> None:
        model = ActorCritic()
        batch = torch.zeros((2, OBSERVATION_SIZE), dtype=torch.float32)
        logits, values = model(batch)
        self.assertEqual(tuple(logits.shape), (2, len(ACTION_NAMES)))
        self.assertEqual(tuple(values.shape), (2,))

    def test_agent_returns_allowlisted_action(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = BrainAgent(
                seed=1234,
                checkpoint_path=root / "baseline.pt",
                trained_checkpoint_path=root / "trained.pt",
            )
            decision = agent.choose_action(SAMPLE_OBSERVATION)
            self.assertIn(decision["action_name"], ACTION_NAMES)
            self.assertIn(decision["action_index"], range(len(ACTION_NAMES)))
            self.assertEqual(decision["duration_ticks"], 8)
            self.assertTrue(math.isfinite(decision["log_probability"]))
            self.assertTrue(math.isfinite(decision["value_estimate"]))
            self.assertAlmostEqual(sum(decision["probabilities"]), 1.0, places=5)

    def test_initial_weights_are_saved_and_reloaded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.pt"
            trained = root / "trained.pt"
            first = BrainAgent(
                seed=1234,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
            )
            self.assertEqual(first.checkpoint_status, "created_untrained")
            self.assertTrue(baseline.exists())

            second = BrainAgent(
                seed=99,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
            )
            self.assertEqual(second.checkpoint_status, "loaded_untrained_baseline")
            for first_parameter, second_parameter in zip(
                first.model.parameters(), second.model.parameters()
            ):
                self.assertTrue(torch.equal(first_parameter, second_parameter))

    def test_ppo_update_saves_separate_trained_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.pt"
            trained = root / "trained.pt"
            agent = BrainAgent(
                seed=77,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
            )
            agent.trainer.rollout_size = 8

            for index in range(8):
                observation = dict(SAMPLE_OBSERVATION)
                observation["position"] = {
                    "x": float(index * 5),
                    "y": 64.0,
                    "z": float(index * 4),
                }
                decision = agent.choose_action(observation)
                next_observation = dict(observation)
                next_observation["position"] = {
                    "x": float(index * 5 + 1),
                    "y": 64.0,
                    "z": float(index * 4),
                }
                metrics = agent.add_transition(
                    {
                        "observation": observation,
                        "action_index": decision["action_index"],
                        "action_parameters": decision["action_parameters"],
                        "old_log_probability": decision["log_probability"],
                        "value_estimate": decision["value_estimate"],
                        "reward": 0.99 if index % 2 == 0 else -0.01,
                        "next_observation": next_observation,
                        "done": index == 7,
                    }
                )

            self.assertIsNotNone(metrics)
            self.assertEqual(metrics["batch_size"], 8.0)
            self.assertEqual(metrics["update_count"], 1.0)
            self.assertTrue(trained.exists())
            self.assertTrue(baseline.exists())

            resumed = BrainAgent(
                seed=9,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
            )
            self.assertEqual(resumed.checkpoint_status, "loaded_trained")
            self.assertEqual(resumed.trainer.update_count, 1)


    def test_trained_checkpoint_can_be_loaded_frozen_for_evaluation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.pt"
            trained = root / "trained.pt"
            learner = BrainAgent(
                seed=77,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
            )
            learner.trainer.rollout_size = 8

            for index in range(8):
                observation = dict(SAMPLE_OBSERVATION)
                observation["position"] = {
                    "x": float(index * 5),
                    "y": 64.0,
                    "z": float(index * 4),
                }
                decision = learner.choose_action(observation)
                next_observation = dict(observation)
                next_observation["position"] = {
                    "x": float(index * 5 + 1),
                    "y": 64.0,
                    "z": float(index * 4),
                }
                learner.add_transition(
                    {
                        "observation": observation,
                        "action_index": decision["action_index"],
                        "action_parameters": decision["action_parameters"],
                        "old_log_probability": decision["log_probability"],
                        "value_estimate": decision["value_estimate"],
                        "reward": 0.99 if index % 2 == 0 else -0.01,
                        "next_observation": next_observation,
                        "done": index == 7,
                    }
                )

            evaluator = BrainAgent(
                seed=99,
                checkpoint_path=baseline,
                trained_checkpoint_path=trained,
                train=False,
                evaluation_checkpoint_path=trained,
            )
            self.assertEqual(evaluator.checkpoint_status, "loaded_trained_frozen")
            self.assertFalse(evaluator.training_enabled)
            self.assertIsNone(evaluator.trainer)
            for trained_parameter, evaluated_parameter in zip(
                learner.model.parameters(), evaluator.model.parameters()
            ):
                self.assertTrue(torch.equal(trained_parameter, evaluated_parameter))



if __name__ == "__main__":
    unittest.main()
