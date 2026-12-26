"""Tests for bounded intrinsic motivation state."""
from __future__ import annotations

import unittest

from brain.motivation import IntrinsicMotivationState


def observation(biome: str = "plains", health: float = 20.0, hunger: float = 20.0) -> dict:
    return {
        "dimension": "overworld",
        "biome": biome,
        "health": health,
        "hunger": hunger,
        "nearby_entities": [{"entity_type_id": 731}],
    }


class IntrinsicMotivationTests(unittest.TestCase):
    def test_health_and_hunger_needs_reflect_observed_internal_state(self):
        state = IntrinsicMotivationState()
        signals = state.observe(observation(health=5.0, hunger=3.0))
        self.assertEqual(signals["health_need"], 0.75)
        self.assertEqual(signals["hunger_need"], 0.85)

    def test_novelty_is_high_for_new_context_and_declines_on_repetition(self):
        state = IntrinsicMotivationState()
        first = state.observe(observation())["context_novelty"]
        second = state.observe(observation())["context_novelty"]
        different = state.observe(observation(biome="forest"))["context_novelty"]
        self.assertEqual(first, 1.0)
        self.assertLess(second, first)
        self.assertEqual(different, 1.0)

    def test_learning_progress_increases_when_prediction_error_improves(self):
        state = IntrinsicMotivationState()
        prediction = {"reward": 0.0, "health_delta": 0.0}
        for _ in range(8):
            state.observe_prediction(prediction, {"reward": 4.0, "health_delta": -4.0})
        before = state.observe(observation())["learning_progress"]
        improved_error = state.observe_prediction(
            prediction,
            {"reward": 0.5, "health_delta": -0.5},
        )
        after = state.observe(observation())["learning_progress"]
        self.assertGreater(improved_error, 0.0)
        self.assertGreater(after, before)

    def test_worsening_prediction_error_does_not_create_positive_progress(self):
        state = IntrinsicMotivationState()
        prediction = {"reward": 0.0}
        for _ in range(8):
            state.observe_prediction(prediction, {"reward": 0.1})
        state.observe_prediction(prediction, {"reward": 5.0})
        signals = state.observe(observation())
        self.assertEqual(signals["learning_progress"], 0.0)

    def test_missing_sensors_are_reported_as_unknown(self):
        signals = IntrinsicMotivationState().observe({"nearby_entities": []})
        self.assertIsNone(signals["health_need"])
        self.assertIsNone(signals["hunger_need"])

    def test_context_memory_is_bounded(self):
        state = IntrinsicMotivationState(maximum_contexts=2)
        state.observe(observation("plains"))
        state.observe(observation("forest"))
        state.observe(observation("desert"))
        self.assertEqual(len(state._context_counts), 2)

    def test_state_dict_round_trip_preserves_signals(self):
        state = IntrinsicMotivationState()
        state.observe(observation())
        for value in (4.0, 3.0, 2.0, 1.0):
            state.observe_prediction({"reward": 0.0}, {"reward": value})
        restored = IntrinsicMotivationState.from_state_dict(state.state_dict())
        self.assertEqual(
            restored.observe(observation()),
            state.observe(observation()),
        )

    def test_invalid_configuration_and_state_are_rejected(self):
        with self.assertRaises(ValueError):
            IntrinsicMotivationState(maximum_contexts=0)
        with self.assertRaises(ValueError):
            IntrinsicMotivationState(fast_error_alpha=0.1, slow_error_alpha=0.5)
        with self.assertRaises(ValueError):
            IntrinsicMotivationState.from_state_dict({"version": 12})


if __name__ == "__main__":
    unittest.main()
