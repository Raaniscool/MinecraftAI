"""Tests for the fixed-schema cognitive feature adapter."""
from __future__ import annotations

import hashlib
import math
import unittest

import torch

from brain.cognitive_features import (
    ACTION_OUTCOME_FEATURE_NAMES,
    COGNITIVE_ACTION_NAMES,
    COGNITIVE_FEATURE_COUNT,
    COGNITIVE_FEATURE_NAMES,
    COGNITIVE_FEATURE_SCHEMA_VERSION,
    COGNITIVE_FEATURE_SCHEMA_SHA256,
    MOTIVATION_FEATURE_NAMES,
    append_cognitive_features,
    encode_cognitive_features,
    expand_first_layer_weight,
)


class FakeWorldModel:
    def __init__(self, predictions=None):
        self.predictions = predictions or {}
        self.calls = []

    def predict(self, observation, action_name):
        self.calls.append(action_name)
        return self.predictions.get(action_name)


class CognitiveFeatureTests(unittest.TestCase):
    def test_schema_is_fixed_and_includes_the_complete_action_vocabulary(self):
        self.assertEqual(COGNITIVE_FEATURE_SCHEMA_VERSION, 2)
        self.assertEqual(len(MOTIVATION_FEATURE_NAMES), 8)
        self.assertEqual(len(ACTION_OUTCOME_FEATURE_NAMES), 11)
        self.assertEqual(COGNITIVE_FEATURE_COUNT, 8 + 11 * len(COGNITIVE_ACTION_NAMES))
        self.assertEqual(COGNITIVE_FEATURE_COUNT, len(COGNITIVE_FEATURE_NAMES))
        self.assertEqual(len(COGNITIVE_FEATURE_SCHEMA_SHA256), 64)
        expected_hash = hashlib.sha256(
            (
                f"cognitive-feature-schema-v{COGNITIVE_FEATURE_SCHEMA_VERSION}\n"
                + "\n".join(COGNITIVE_FEATURE_NAMES)
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(COGNITIVE_FEATURE_SCHEMA_SHA256, expected_hash)
        self.assertEqual(len(set(COGNITIVE_FEATURE_NAMES)), COGNITIVE_FEATURE_COUNT)
        self.assertIn("attack_entity", COGNITIVE_ACTION_NAMES)

    def test_all_features_are_finite_and_normalized(self):
        model = FakeWorldModel({
            "forward": {
                "support_confidence": 0.75,
                "expected_reward": 2.0,
                "reward_stddev": 1.5,
                "expected_health_delta": -2.0,
                "expected_hunger_delta": -1.0,
                "death_probability": 0.1,
                "expected_movement_distance": 4.0,
            }
        })
        features = encode_cognitive_features(
            {"health": 10, "hunger": 8, "biome": "plains"},
            {
                "health_need": 0.5,
                "hunger_need": 0.6,
                "context_novelty": 1.0,
                "learning_progress": 0.2,
                "prediction_error": 3.0,
            },
            model,
        )
        self.assertEqual(len(features), COGNITIVE_FEATURE_COUNT)
        self.assertTrue(all(math.isfinite(x) and 0.0 <= x <= 1.0 for x in features))
        self.assertEqual(tuple(model.calls), COGNITIVE_ACTION_NAMES)

    def test_missing_prediction_and_missing_sensors_have_explicit_masks(self):
        model = FakeWorldModel()
        features = encode_cognitive_features(
            {"biome": "plains"},
            {"health_need": None, "hunger_need": None, "prediction_error": None},
            model,
        )
        self.assertEqual(len(features), COGNITIVE_FEATURE_COUNT)
        self.assertEqual(features[0:4], (0.0, 0.0, 0.0, 0.0))
        self.assertEqual(features[6:8], (0.0, 0.0))
        self.assertEqual(set(features[8:]), {0.0})

    def test_missing_world_model_produces_zero_outcome_tail(self):
        features = encode_cognitive_features(
            {},
            {"context_novelty": 0.5, "learning_progress": 0.25},
            None,
        )
        self.assertEqual(len(features), COGNITIVE_FEATURE_COUNT)
        self.assertEqual(set(features[8:]), {0.0})

    def test_prediction_with_missing_delta_sensor_marks_it_unknown(self):
        model = FakeWorldModel({
            "forward": {
                "support_confidence": 0.5,
                "expected_reward": 0.0,
                "reward_stddev": 0.0,
                "expected_health_delta": None,
                "expected_hunger_delta": -1.0,
                "death_probability": 0.25,
                "expected_movement_distance": None,
            }
        })
        features = encode_cognitive_features({}, {}, model)
        start = len(MOTIVATION_FEATURE_NAMES)
        names = ACTION_OUTCOME_FEATURE_NAMES
        index = start + COGNITIVE_ACTION_NAMES.index("forward") * len(names)
        self.assertEqual(features[index + names.index("health_delta_known")], 0.0)
        self.assertEqual(features[index + names.index("hunger_delta_known")], 1.0)
        self.assertEqual(features[index + names.index("movement_distance_known")], 0.0)

    def test_encoder_preserves_input_signals_and_uses_stable_action_order(self):
        model = FakeWorldModel()
        signals = {"health_need": 0.2, "context_novelty": 0.8}
        before = dict(signals)
        encode_cognitive_features({}, signals, model)
        self.assertEqual(signals, before)
        self.assertEqual(model.calls, list(COGNITIVE_ACTION_NAMES))

    def test_append_helper_preserves_base_prefix_and_checks_schema_identity(self):
        base = [float(index) for index in range(16)]
        cognitive = [0.25] * COGNITIVE_FEATURE_COUNT
        combined = append_cognitive_features(
            base,
            cognitive,
            expected_base_size=16,
        )
        self.assertEqual(combined[:16], tuple(base))
        self.assertEqual(combined[16:], tuple(cognitive))
        self.assertEqual(len(combined), 16 + COGNITIVE_FEATURE_COUNT)

    def test_append_helper_rejects_width_version_fingerprint_and_invalid_values(self):
        features = [0.25] * COGNITIVE_FEATURE_COUNT
        with self.assertRaises(ValueError):
            append_cognitive_features([0.0], features, expected_base_size=2)
        with self.assertRaises(ValueError):
            append_cognitive_features([0.0], features[:-1], expected_base_size=1)
        with self.assertRaises(ValueError):
            append_cognitive_features(
                [0.0], features, expected_base_size=1, schema_version=1
            )
        with self.assertRaises(ValueError):
            append_cognitive_features(
                [0.0], features, expected_base_size=1, schema_version=True
            )
        with self.assertRaises(ValueError):
            append_cognitive_features(
                [0.0], features, expected_base_size=1, schema_version=2.0
            )
        with self.assertRaises(ValueError):
            append_cognitive_features(
                [0.0], features, expected_base_size=1, schema_sha256="0" * 64
            )
        bad = list(features)
        bad[-1] = float("nan")
        with self.assertRaises(ValueError):
            append_cognitive_features([0.0], bad, expected_base_size=1)
        with self.assertRaises(ValueError):
            append_cognitive_features([float("inf")], features, expected_base_size=1)

    def test_first_layer_weight_expansion_preserves_prefix_and_zeros_new_tail(self):
        original = torch.randn(64, 37, dtype=torch.float32)
        before = original.clone()
        expanded = expand_first_layer_weight(
            original,
            expected_input_size=37,
        )
        self.assertEqual(tuple(expanded.shape), (64, 37 + COGNITIVE_FEATURE_COUNT))
        torch.testing.assert_close(expanded[:, :37], before)
        self.assertTrue(torch.count_nonzero(expanded[:, 37:]).item() == 0)
        torch.testing.assert_close(original, before)
        self.assertEqual(expanded.dtype, original.dtype)
        self.assertEqual(expanded.device, original.device)

    def test_first_layer_weight_expansion_rejects_wrong_shape_and_sizes(self):
        with self.assertRaises(ValueError):
            expand_first_layer_weight(torch.zeros(4, 8, 1), expected_input_size=8)
        with self.assertRaises(ValueError):
            expand_first_layer_weight(torch.zeros(4, 8), expected_input_size=7)
        with self.assertRaises(ValueError):
            expand_first_layer_weight(torch.zeros(4, 8), expected_input_size=True)
        with self.assertRaises(ValueError):
            expand_first_layer_weight(torch.zeros(4, 8), expected_input_size=8, appended_feature_count=0)
        with self.assertRaises(ValueError):
            expand_first_layer_weight(
                torch.zeros(4, 8),
                expected_input_size=8,
                appended_feature_count=COGNITIVE_FEATURE_COUNT - 1,
            )
        with self.assertRaises(ValueError):
            expand_first_layer_weight([[0.0]], expected_input_size=1)

    def test_invalid_arguments_and_nonfinite_signals_are_handled(self):
        with self.assertRaises(ValueError):
            encode_cognitive_features([], {}, None)
        with self.assertRaises(ValueError):
            encode_cognitive_features({}, [], None)
        features = encode_cognitive_features(
            {},
            {
                "health_need": float("nan"),
                "hunger_need": float("inf"),
                "context_novelty": float("nan"),
                "learning_progress": float("inf"),
                "prediction_error": float("nan"),
            },
            None,
        )
        self.assertTrue(all(math.isfinite(x) for x in features))
        self.assertTrue(all(0.0 <= x <= 1.0 for x in features))


if __name__ == "__main__":
    unittest.main()
