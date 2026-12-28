"""Tests for the empirical one-step outcome model."""
from __future__ import annotations

import unittest

from brain.world_model import (
    OutcomeBucket,
    RunningMoments,
    TransitionOutcomeModel,
    context_key_for_observation,
    legacy_context_key_for_observation,
)


def observation(
    *,
    biome: str = "plains",
    health: float = 20.0,
    hunger: float = 20.0,
    entities: tuple[int, ...] = (731,),
    x: float = 0.0,
    z: float = 0.0,
) -> dict:
    return {
        "dimension": "overworld",
        "biome": biome,
        "health": health,
        "hunger": hunger,
        "position": {"x": x, "y": 64, "z": z},
        "nearby_entities": [
            {"entity_type_id": entity_id} for entity_id in entities
        ],
    }


class TransitionOutcomeModelTests(unittest.TestCase):
    def test_context_key_is_stable_and_uses_coarse_observable_features(self):
        first = observation(x=1.0, z=2.0)
        second = observation(x=4.0, z=5.0)
        self.assertEqual(
            context_key_for_observation(first),
            context_key_for_observation(second),
        )
        self.assertNotEqual(
            context_key_for_observation(first),
            context_key_for_observation(observation(biome="forest")),
        )

    def test_stable_entity_names_ignore_server_specific_registry_ids(self):
        first = observation(entities=(731,))
        second = observation(entities=(999,))
        first["nearby_entities"][0]["name"] = "zombie"
        second["nearby_entities"][0]["name"] = "zombie"
        self.assertEqual(
            context_key_for_observation(first),
            context_key_for_observation(second),
        )

    def test_unknown_placeholder_falls_back_to_numeric_entity_identity(self):
        first = observation(entities=(731,))
        second = observation(entities=(999,))
        first["nearby_entities"][0]["name"] = "unknown"
        second["nearby_entities"][0]["name"] = "unknown"
        self.assertNotEqual(
            context_key_for_observation(first),
            context_key_for_observation(second),
        )

    def test_entity_name_fallback_is_used_when_primary_name_is_unknown(self):
        first = observation(entities=(731,))
        second = observation(entities=(999,))
        first["nearby_entities"][0].update({
            "name": "unknown", "entity_name": "zombie"
        })
        second["nearby_entities"][0].update({
            "name": "unknown", "entity_name": "zombie"
        })
        self.assertEqual(
            context_key_for_observation(first),
            context_key_for_observation(second),
        )

    def test_old_numeric_contexts_remain_available_as_prediction_fallback(self):
        before = observation()
        legacy_key = legacy_context_key_for_observation(before)
        model = TransitionOutcomeModel(minimum_context_samples=1)
        bucket = OutcomeBucket()
        bucket.update(
            reward=2.0,
            health_delta=None,
            hunger_delta=None,
            movement_distance=None,
            death_observed=False,
        )
        model._by_context[("wait", legacy_key)] = bucket

        named = observation()
        named["nearby_entities"][0]["name"] = "zombie"
        prediction = model.predict(named, "wait")
        self.assertIsNotNone(prediction)
        self.assertEqual(prediction["source_level"], "action_context")
        self.assertEqual(prediction["support"], 1)

    def test_sparse_stable_context_does_not_shadow_supported_legacy_context(self):
        before = observation()
        legacy_key = legacy_context_key_for_observation(before)
        named = observation()
        named["nearby_entities"][0]["name"] = "zombie"
        stable_key = context_key_for_observation(named)

        model = TransitionOutcomeModel(minimum_context_samples=2)
        legacy_bucket = OutcomeBucket()
        legacy_bucket.update(
            reward=2.0, health_delta=None, hunger_delta=None,
            movement_distance=None, death_observed=False,
        )
        legacy_bucket.update(
            reward=4.0, health_delta=None, hunger_delta=None,
            movement_distance=None, death_observed=False,
        )
        sparse_stable_bucket = OutcomeBucket()
        sparse_stable_bucket.update(
            reward=-10.0, health_delta=None, hunger_delta=None,
            movement_distance=None, death_observed=False,
        )
        model._by_context[("wait", legacy_key)] = legacy_bucket
        model._by_context[("wait", stable_key)] = sparse_stable_bucket

        prediction = model.predict(named, "wait")
        self.assertIsNotNone(prediction)
        self.assertEqual(prediction["source_level"], "action_context")
        self.assertEqual(prediction["support"], 2)
        self.assertEqual(prediction["expected_reward"], 3.0)

    def test_nested_environment_schema_matches_flat_legacy_context(self):
        flat = observation(biome="forest")
        nested = {
            "health": flat["health"],
            "hunger": flat["hunger"],
            "nearby_entities": flat["nearby_entities"],
            "environment": {
                "dimension": "overworld",
                "biome": "forest",
            },
        }
        self.assertEqual(
            context_key_for_observation(flat),
            context_key_for_observation(nested),
        )

    def test_prediction_requires_minimum_support(self):
        model = TransitionOutcomeModel(
            minimum_context_samples=2,
            minimum_action_samples=4,
            minimum_global_samples=6,
        )
        before = observation()
        after = observation(health=19.0, hunger=18.0, x=1.0)
        self.assertTrue(
            model.observe_transition(before, "move_forward", after, reward=0.5, policy_action_attempted=True)
        )
        self.assertIsNone(model.predict(before, "move_forward"))

    def test_context_prediction_reports_means_variance_and_support(self):
        model = TransitionOutcomeModel(minimum_context_samples=2)
        before = observation()
        model.observe_transition(
            before, "move_forward",
            observation(health=19.0, hunger=18.0, x=1.0),
            reward=1.0,
            policy_action_attempted=True,
        )
        model.observe_transition(
            before, "move_forward",
            observation(health=18.0, hunger=17.0, x=2.0),
            reward=3.0,
            policy_action_attempted=True,
        )
        prediction = model.predict(before, "move_forward")
        self.assertIsNotNone(prediction)
        self.assertEqual(prediction["source_level"], "action_context")
        self.assertEqual(prediction["support"], 2)
        self.assertAlmostEqual(prediction["expected_reward"], 2.0)
        self.assertAlmostEqual(prediction["expected_health_delta"], -1.5)
        self.assertAlmostEqual(prediction["expected_hunger_delta"], -1.5)
        self.assertAlmostEqual(prediction["expected_movement_distance"], 1.5)
        self.assertFalse(prediction["causal_claim_allowed"])

    def test_backs_off_to_action_and_then_global_statistics(self):
        model = TransitionOutcomeModel(
            minimum_context_samples=3,
            minimum_action_samples=2,
            minimum_global_samples=3,
        )
        plains = observation()
        forest = observation(biome="forest")
        for value in (1.0, 3.0):
            model.observe_transition(
                plains, "move_forward",
                observation(health=19.0), reward=value,
                policy_action_attempted=True,
            )
        action_prediction = model.predict(forest, "move_forward")
        self.assertEqual(action_prediction["source_level"], "action")

        model.observe_transition(
            forest, "attack_entity",
            observation(biome="forest", health=18.0), reward=-2.0,
            policy_action_attempted=True,
        )
        global_prediction = model.predict(observation(biome="desert"), "unknown_action")
        self.assertEqual(global_prediction["source_level"], "global")

    def test_action_is_not_assumed_executed_by_default(self):
        model = TransitionOutcomeModel(minimum_global_samples=1)
        accepted = model.observe_transition(
            observation(),
            "move_forward",
            observation(x=1.0),
            reward=1.0,
        )
        self.assertFalse(accepted)
        self.assertEqual(model._global.count, 0)

    def test_unexecuted_or_overridden_policy_action_is_excluded(self):
        model = TransitionOutcomeModel(minimum_global_samples=1)
        accepted = model.observe_transition(
            observation(),
            "move_forward",
            observation(x=2.0),
            reward=1.0,
            policy_action_attempted=False,
        )
        self.assertFalse(accepted)
        self.assertIsNone(model.predict(observation(), "move_forward"))

    def test_terminal_flag_is_not_mistaken_for_death(self):
        model = TransitionOutcomeModel(minimum_context_samples=1)
        before = observation()
        model.observe_transition(
            before,
            "wait",
            before,
            reward=0.0,
            death_observed=False,
            policy_action_attempted=True,
        )
        prediction = model.predict(before, "wait")
        self.assertAlmostEqual(prediction["death_probability"], 0.25)

    def test_context_memory_is_bounded(self):
        model = TransitionOutcomeModel(maximum_contexts=2)
        for index, biome in enumerate(("plains", "forest", "desert")):
            before = observation(biome=biome)
            model.observe_transition(before, "wait", before, reward=float(index), policy_action_attempted=True)
        self.assertEqual(len(model._by_context), 2)

    def test_state_dict_round_trip_preserves_predictions(self):
        model = TransitionOutcomeModel(minimum_context_samples=2)
        before = observation()
        model.observe_transition(before, "wait", observation(health=19.0), reward=-1.0, policy_action_attempted=True)
        model.observe_transition(before, "wait", observation(health=18.0), reward=1.0, policy_action_attempted=True)
        restored = TransitionOutcomeModel.from_state_dict(model.state_dict())
        self.assertEqual(
            restored.predict(before, "wait"),
            model.predict(before, "wait"),
        )

    def test_running_moments_rejects_impossible_empty_statistics(self):
        with self.assertRaises(ValueError):
            RunningMoments.from_dict({"count": 0, "mean": 7.0, "m2": 0.0})
        with self.assertRaises(ValueError):
            RunningMoments.from_dict({"count": 0, "mean": 0.0, "m2": 2.0})

    def test_running_moments_rejects_nonzero_single_sample_variance(self):
        with self.assertRaises(ValueError):
            RunningMoments.from_dict({"count": 1, "mean": 3.0, "m2": 0.5})

    def test_running_moments_accepts_valid_empty_and_single_sample_states(self):
        empty = RunningMoments.from_dict({"count": 0, "mean": 0.0, "m2": 0.0})
        single = RunningMoments.from_dict({"count": 1, "mean": 3.0, "m2": 0.0})
        self.assertEqual(empty.variance, 0.0)
        self.assertEqual(single.variance, 0.0)

    def test_invalid_state_version_is_rejected(self):
        with self.assertRaises(ValueError):
            TransitionOutcomeModel.from_state_dict({"version": 999})


if __name__ == "__main__":
    unittest.main()
