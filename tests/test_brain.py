"""Tests for MINEBRAIN's first untrained neural policy."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import torch

from brain.agent import BrainAgent
from brain.encoder import OBSERVATION_SIZE, encode_observation
from brain.model import ACTION_NAMES, ActorCritic


SAMPLE_OBSERVATION = {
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
        self.assertTrue(all(math.isfinite(value) for value in encoded))

    def test_model_output_shapes(self) -> None:
        model = ActorCritic()
        batch = torch.zeros((2, OBSERVATION_SIZE), dtype=torch.float32)
        logits, values = model(batch)
        self.assertEqual(tuple(logits.shape), (2, len(ACTION_NAMES)))
        self.assertEqual(tuple(values.shape), (2,))

    def test_agent_returns_allowlisted_action(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            agent = BrainAgent(
                seed=1234, checkpoint_path=Path(directory) / "agent.pt"
            )
            decision = agent.choose_action(SAMPLE_OBSERVATION)
            self.assertIn(decision["action_name"], ACTION_NAMES)
            self.assertEqual(decision["duration_ticks"], 8)
            self.assertTrue(math.isfinite(decision["value_estimate"]))
            self.assertAlmostEqual(sum(decision["probabilities"]), 1.0, places=5)

    def test_initial_weights_are_saved_and_reloaded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "agent.pt"
            first = BrainAgent(seed=1234, checkpoint_path=checkpoint)
            self.assertEqual(first.checkpoint_status, "created_untrained")
            self.assertTrue(checkpoint.exists())

            second = BrainAgent(seed=99, checkpoint_path=checkpoint)
            self.assertEqual(second.checkpoint_status, "loaded")
            for first_parameter, second_parameter in zip(
                first.model.parameters(), second.model.parameters()
            ):
                self.assertTrue(torch.equal(first_parameter, second_parameter))


if __name__ == "__main__":
    unittest.main()
