"""Tests for MINEBRAIN's neural policy and PPO learning loop."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import torch

from brain.agent import (
    BrainAgent,
    LEGACY_V8_ACTION_NAMES,
    LEGACY_V9_ACTION_NAMES,
    LEGACY_V10_ACTION_NAMES,
    LEGACY_V11_ACTION_NAMES,
    MODEL_VERSION,
)
from brain.actions import build_action_masks
from brain.encoder import (
    CANDIDATE_FEATURE_COUNT,
    LEGACY_CANDIDATE_FEATURE_COUNT,
    PLACEMENT_CANDIDATE_FEATURE_COUNT,
    MEMORY_FEATURE_COUNT,
    NAVIGATION_FEATURE_COUNT,
    LEGACY_V12_OBSERVATION_SIZE,
    MEMORY_SUMMARY_FEATURE_COUNT,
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


def legacy_action_state(model: ActorCritic) -> dict[str, torch.Tensor]:
    """Build a true pre-place_block checkpoint state from the current test model."""
    state = {
        name: value.detach().clone()
        for name, value in model.state_dict().items()
    }
    legacy_action_count = len(LEGACY_V9_ACTION_NAMES)
    state["policy_head.weight"] = state["policy_head.weight"][:legacy_action_count].clone()
    state["policy_head.bias"] = state["policy_head.bias"][:legacy_action_count].clone()
    return state


class BrainTests(unittest.TestCase):
    def test_unequip_parameter_mask_only_allows_occupied_slots(self) -> None:
        observation = {
            "inventory": {
                "slots": [],
                "equipment": {
                    "main_hand": {"name": "iron_sword"},
                    "helmet": None,
                    "chestplate": None,
                    "leggings": None,
                    "boots": {"name": "iron_boots"},
                    "offhand": None,
                },
            }
        }
        action_index = ACTION_NAMES.index("inventory_unequip")
        general_masks = build_action_masks(observation)
        unequip_masks = build_action_masks(
            observation, action_name="inventory_unequip"
        )

        self.assertTrue(general_masks["action"][action_index])
        self.assertEqual(
            unequip_masks["equipment_destination"],
            [True, False, False, False, True, False],
        )

    def test_unequip_is_unavailable_when_all_equipment_slots_are_empty(self) -> None:
        observation = {
            "inventory": {
                "slots": [],
                "equipment": {
                    "main_hand": None,
                    "helmet": None,
                    "chestplate": None,
                    "leggings": None,
                    "boots": None,
                    "offhand": None,
                },
            }
        }
        masks = build_action_masks(observation, action_name="inventory_unequip")
        self.assertFalse(masks["action"][ACTION_NAMES.index("inventory_unequip")])
        self.assertFalse(any(masks["equipment_destination"]))

    def test_eat_food_mask_uses_observed_food_metadata(self) -> None:
        observation = {
            "inventory": {
                "slots": [
                    {
                        "slot": 9,
                        "item": {
                            "name": "new_food_from_registry",
                            "count": 1,
                            "is_food": True,
                        },
                    },
                    {
                        "slot": 10,
                        "item": {
                            "name": "ordinary_item",
                            "count": 1,
                            "is_food": False,
                        },
                    },
                ],
                "equipment": {},
            }
        }
        masks = build_action_masks(observation, action_name="eat_food")
        self.assertTrue(masks["action"][ACTION_NAMES.index("eat_food")])
        self.assertTrue(masks["inventory_slot"][9])
        self.assertFalse(masks["inventory_slot"][10])

    def test_eat_food_mask_does_not_guess_without_food_metadata(self) -> None:
        observation = {
            "inventory": {
                "slots": [
                    {"slot": 9, "item": {"name": "bread", "count": 1}},
                ],
                "equipment": {},
            }
        }
        masks = build_action_masks(observation, action_name="eat_food")
        self.assertFalse(masks["action"][ACTION_NAMES.index("eat_food")])
        self.assertFalse(masks["inventory_slot"][9])

    def test_encoder_returns_fixed_finite_vector(self) -> None:
        encoded = encode_observation(SAMPLE_OBSERVATION)
        self.assertEqual(len(encoded), OBSERVATION_SIZE)
        self.assertEqual(OBSERVATION_SCHEMA_VERSION, 10)
        self.assertTrue(all(math.isfinite(value) for value in encoded))
        self.assertNotEqual(encoded[4], 0.0)
        self.assertNotEqual(encoded[5], 0.0)

    def test_memory_features_remain_in_the_v12_prefix_and_default_to_zero(self) -> None:
        plain = encode_observation(SAMPLE_OBSERVATION)
        memory_start = LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT
        self.assertEqual(
            plain[memory_start:LEGACY_V12_OBSERVATION_SIZE],
            [0.0] * MEMORY_FEATURE_COUNT,
        )

        enriched = dict(SAMPLE_OBSERVATION)
        expected = [
            0.1, 0.2, 0.3, 0.4, 0.5,
            0.6, 0.7, 0.8, 0.15, 0.25,
        ]
        entity_expected = [0.9, 0.6, 0.4, 0.2] * 8
        enriched["memory_context"] = {
            "features": expected,
            "entity_features": entity_expected,
        }
        encoded = encode_observation(enriched)
        self.assertEqual(
            encoded[memory_start:LEGACY_V12_OBSERVATION_SIZE],
            expected + entity_expected,
        )
        self.assertEqual(MEMORY_SUMMARY_FEATURE_COUNT, len(expected))

    def test_model_output_shapes(self) -> None:
        model = ActorCritic()
        batch = torch.zeros((2, OBSERVATION_SIZE), dtype=torch.float32)
        logits, values = model(batch)
        self.assertEqual(tuple(logits.shape), (2, len(ACTION_NAMES)))
        self.assertEqual(tuple(values.shape), (2,))

    def test_v10_checkpoint_migrates_with_zero_initialized_sneak_and_sprint(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline_path = root / "minebrain_actor_critic_v13.pt"
            legacy_baseline_path = root / "minebrain_actor_critic_v12.pt"
            trained_path = root / "minebrain_ppo_v13.pt"
            old_model = ActorCritic(observation_size=LEGACY_V12_OBSERVATION_SIZE)
            old_state = {
                name: value.detach().clone()
                for name, value in old_model.state_dict().items()
            }
            legacy_count = len(LEGACY_V10_ACTION_NAMES)
            old_state["policy_head.weight"] = old_state["policy_head.weight"][:legacy_count].clone()
            old_state["policy_head.bias"] = old_state["policy_head.bias"][:legacy_count].clone()
            torch.save({
                "model_version": 10,
                "observation_size": LEGACY_V12_OBSERVATION_SIZE,
                "observation_schema_version": 9,
                "action_names": LEGACY_V10_ACTION_NAMES,
                "trained": False,
                "model_state_dict": old_state,
            }, legacy_baseline_path)

            agent = BrainAgent(
                seed=7,
                checkpoint_path=baseline_path,
                trained_checkpoint_path=trained_path,
            )
            migrated = torch.load(baseline_path, map_location="cpu", weights_only=True)
            self.assertEqual(migrated["model_version"], MODEL_VERSION)
            self.assertEqual(tuple(migrated["action_names"]), ACTION_NAMES)
            for name in LEGACY_V10_ACTION_NAMES:
                index = LEGACY_V10_ACTION_NAMES.index(name)
                self.assertTrue(torch.equal(
                    agent.model.policy_head.weight[ACTION_NAMES.index(name)],
                    old_state["policy_head.weight"][index],
                ))
            for name in ("sneak_forward", "sprint_forward"):
                index = ACTION_NAMES.index(name)
                self.assertTrue(torch.equal(
                    agent.model.policy_head.weight[index],
                    torch.zeros_like(agent.model.policy_head.weight[index]),
                ))
                self.assertEqual(float(agent.model.policy_head.bias[index]), 0.0)

    def test_v11_checkpoint_migrates_new_movement_actions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "minebrain_actor_critic_v13.pt"
            legacy_baseline = root / "minebrain_actor_critic_v13.pt"
            trained = root / "minebrain_ppo_v13.pt"
            old_model = ActorCritic(observation_size=LEGACY_V12_OBSERVATION_SIZE)
            state = {name: value.detach().clone() for name, value in old_model.state_dict().items()}
            old_count = len(LEGACY_V11_ACTION_NAMES)
            state["policy_head.weight"] = state["policy_head.weight"][:old_count].clone()
            state["policy_head.bias"] = state["policy_head.bias"][:old_count].clone()
            torch.save({"model_version": 11, "observation_size": OBSERVATION_SIZE, "observation_schema_version": OBSERVATION_SCHEMA_VERSION, "action_names": LEGACY_V11_ACTION_NAMES, "trained": False, "model_state_dict": state}, legacy_baseline)
            agent = BrainAgent(seed=8, checkpoint_path=baseline, trained_checkpoint_path=trained)
            migrated = torch.load(baseline, map_location="cpu", weights_only=True)
            self.assertEqual(migrated["model_version"], MODEL_VERSION)
            added = set(ACTION_NAMES) - set(LEGACY_V11_ACTION_NAMES)
            self.assertEqual(len(added), 12)
            for name in added:
                index = ACTION_NAMES.index(name)
                self.assertTrue(torch.equal(agent.model.policy_head.weight[index], torch.zeros_like(agent.model.policy_head.weight[index])))
                self.assertEqual(float(agent.model.policy_head.bias[index]), 0.0)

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
            self.assertEqual(
                decision["duration_ticks"],
                8 if decision["action_name"] in {
                    "idle", "forward", "backward", "strafe_left",
                    "strafe_right", "jump", "forward_jump",
                    "sneak_forward", "sprint_forward", "sneak", "backward_jump",
                    "sneak_backward", "sneak_left", "sneak_right", "sprint_left",
                    "sprint_right", "sprint_jump", "swim_up", "swim_down",
                } else 1,
            )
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


    def test_v5_checkpoint_migrates_without_changing_old_input_weights(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_size = LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT - CANDIDATE_FEATURE_COUNT - NAVIGATION_FEATURE_COUNT
            old_model = ActorCritic(observation_size=old_size)
            old_path = root / "minebrain_actor_critic_v5.pt"
            new_path = root / "minebrain_actor_critic_v13.pt"
            old_weight = old_model.trunk[0].weight.detach().clone()
            torch.save(
                {
                    "model_version": 5,
                    "observation_size": old_size,
                    "observation_schema_version": 5,
                    "action_names": LEGACY_V9_ACTION_NAMES,
                    "trained": False,
                    "model_state_dict": legacy_action_state(old_model),
                },
                old_path,
            )

            migrated = BrainAgent(
                seed=17,
                checkpoint_path=new_path,
                trained_checkpoint_path=root / "minebrain_ppo_v13.pt",
            )
            self.assertEqual(migrated.checkpoint_status, "migrated_legacy_baseline")
            self.assertTrue(new_path.exists())
            new_weight = migrated.model.trunk[0].weight.detach()
            self.assertTrue(torch.equal(new_weight[:, :old_size], old_weight))
            self.assertTrue(torch.equal(
                new_weight[:, old_size:],
                torch.zeros_like(new_weight[:, old_size:]),
            ))

    def test_v6_checkpoint_migrates_memory_weights_to_new_tail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_size = LEGACY_V12_OBSERVATION_SIZE - CANDIDATE_FEATURE_COUNT - NAVIGATION_FEATURE_COUNT
            old_model = ActorCritic(observation_size=old_size)
            old_path = root / "minebrain_actor_critic_v6.pt"
            new_path = root / "minebrain_actor_critic_v13.pt"
            old_weight = old_model.trunk[0].weight.detach().clone()
            base_size = old_size - MEMORY_FEATURE_COUNT
            torch.save(
                {
                    "model_version": 6,
                    "observation_size": old_size,
                    "observation_schema_version": 6,
                    "action_names": LEGACY_V9_ACTION_NAMES,
                    "trained": False,
                    "model_state_dict": legacy_action_state(old_model),
                },
                old_path,
            )

            migrated = BrainAgent(
                seed=21,
                checkpoint_path=new_path,
                trained_checkpoint_path=root / "minebrain_ppo_v13.pt",
            )
            self.assertEqual(migrated.checkpoint_status, "migrated_legacy_baseline")
            self.assertTrue(new_path.exists())
            new_weight = migrated.model.trunk[0].weight.detach()
            self.assertTrue(torch.equal(new_weight[:, :base_size], old_weight[:, :base_size]))
            candidate_end = base_size + CANDIDATE_FEATURE_COUNT
            navigation_end = candidate_end + NAVIGATION_FEATURE_COUNT
            self.assertTrue(torch.equal(
                new_weight[:, base_size:candidate_end],
                torch.zeros_like(new_weight[:, base_size:candidate_end]),
            ))
            self.assertTrue(torch.equal(
                new_weight[:, candidate_end:navigation_end],
                torch.zeros_like(new_weight[:, candidate_end:navigation_end]),
            ))
            self.assertTrue(torch.equal(
                new_weight[:, LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT:LEGACY_V12_OBSERVATION_SIZE],
                old_weight[:, base_size:],
            ))

    def test_v7_checkpoint_migrates_candidate_weights_and_zeroes_new_navigation_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_size = LEGACY_V12_OBSERVATION_SIZE - NAVIGATION_FEATURE_COUNT - PLACEMENT_CANDIDATE_FEATURE_COUNT
            old_model = ActorCritic(observation_size=old_size)
            old_path = root / "minebrain_actor_critic_v7.pt"
            new_path = root / "minebrain_actor_critic_v13.pt"
            old_weight = old_model.trunk[0].weight.detach().clone()
            candidate_end = old_size - MEMORY_FEATURE_COUNT
            torch.save(
                {
                    "model_version": 7,
                    "observation_size": old_size,
                    "observation_schema_version": 7,
                    "action_names": LEGACY_V9_ACTION_NAMES,
                    "trained": False,
                    "model_state_dict": legacy_action_state(old_model),
                },
                old_path,
            )

            migrated = BrainAgent(
                seed=23,
                checkpoint_path=new_path,
                trained_checkpoint_path=root / "minebrain_ppo_v13.pt",
            )
            self.assertEqual(migrated.checkpoint_status, "migrated_legacy_baseline")
            self.assertTrue(new_path.exists())
            new_weight = migrated.model.trunk[0].weight.detach()
            self.assertTrue(torch.equal(
                new_weight[:, :candidate_end],
                old_weight[:, :candidate_end],
            ))
            newly_added_inputs = PLACEMENT_CANDIDATE_FEATURE_COUNT + NAVIGATION_FEATURE_COUNT
            self.assertTrue(torch.equal(
                new_weight[:, candidate_end:candidate_end + newly_added_inputs],
                torch.zeros_like(
                    new_weight[:, candidate_end:candidate_end + newly_added_inputs]
                ),
            ))
            self.assertTrue(torch.equal(
                new_weight[:, LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT:LEGACY_V12_OBSERVATION_SIZE],
                old_weight[:, candidate_end:],
            ))

    def test_v8_legacy_entity_action_weights_are_reset_during_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_model = ActorCritic(
                observation_size=LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
            )
            with torch.no_grad():
                old_model.policy_head.weight.fill_(1.5)
                old_model.policy_head.bias.fill_(2.5)
                old_model.parameter_heads["entity_index"].weight.fill_(3.5)
                old_model.parameter_heads["entity_index"].bias.fill_(4.5)

            old_path = root / "minebrain_actor_critic_v8.pt"
            new_path = root / "minebrain_actor_critic_v13.pt"
            torch.save(
                {
                    "model_version": 8,
                    "observation_size": LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
                    "observation_schema_version": 8,
                    "action_names": LEGACY_V8_ACTION_NAMES,
                    "trained": False,
                    "model_state_dict": legacy_action_state(old_model),
                },
                old_path,
            )

            migrated = BrainAgent(
                seed=29,
                checkpoint_path=new_path,
                trained_checkpoint_path=root / "minebrain_ppo_v13.pt",
            )
            self.assertEqual(MODEL_VERSION, 13)
            self.assertEqual(migrated.checkpoint_status, "migrated_legacy_baseline")
            self.assertTrue(new_path.exists())
            payload = torch.load(new_path, map_location="cpu", weights_only=True)
            self.assertEqual(payload["model_version"], 12)
            self.assertEqual(tuple(payload["action_names"]), ACTION_NAMES)

            for name in ("interact_entity", "attack_entity"):
                index = ACTION_NAMES.index(name)
                self.assertTrue(torch.equal(
                    migrated.model.policy_head.weight[index],
                    torch.zeros_like(migrated.model.policy_head.weight[index]),
                ))
                self.assertEqual(float(migrated.model.policy_head.bias[index]), 0.0)

            craft_index = ACTION_NAMES.index("craft_item")
            self.assertTrue(torch.equal(
                migrated.model.policy_head.weight[craft_index],
                torch.full_like(migrated.model.policy_head.weight[craft_index], 1.5),
            ))
            self.assertTrue(torch.equal(
                migrated.model.parameter_heads["entity_index"].weight,
                torch.zeros_like(migrated.model.parameter_heads["entity_index"].weight),
            ))
            self.assertTrue(torch.equal(
                migrated.model.parameter_heads["entity_index"].bias,
                torch.zeros_like(migrated.model.parameter_heads["entity_index"].bias),
            ))

    def test_v9_checkpoint_migrates_placement_inputs_and_new_action_row(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_size = LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT
            old_model = ActorCritic(
                observation_size=old_size,
            )
            with torch.no_grad():
                old_model.trunk[0].weight.fill_(0.5)
                old_model.policy_head.weight.fill_(1.5)
                old_model.policy_head.bias.fill_(2.5)
            old_path = root / "minebrain_actor_critic_v9.pt"
            new_path = root / "minebrain_actor_critic_v13.pt"
            old_weight = old_model.trunk[0].weight.detach().clone()
            torch.save(
                {
                    "model_version": 9,
                    "observation_size": old_size,
                    "observation_schema_version": 8,
                    "action_names": LEGACY_V9_ACTION_NAMES,
                    "trained": False,
                    "model_state_dict": legacy_action_state(old_model),
                },
                old_path,
            )

            migrated = BrainAgent(
                seed=37,
                checkpoint_path=new_path,
                trained_checkpoint_path=root / "minebrain_ppo_v13.pt",
            )
            self.assertEqual(MODEL_VERSION, 13)
            self.assertEqual(migrated.checkpoint_status, "migrated_legacy_baseline")
            self.assertTrue(new_path.exists())
            new_weight = migrated.model.trunk[0].weight.detach()

            old_base_size = (
                old_size - MEMORY_FEATURE_COUNT - LEGACY_CANDIDATE_FEATURE_COUNT
                - NAVIGATION_FEATURE_COUNT
            )
            old_navigation_start = old_base_size + LEGACY_CANDIDATE_FEATURE_COUNT
            old_navigation_end = old_navigation_start + NAVIGATION_FEATURE_COUNT
            new_navigation_start = old_navigation_start + PLACEMENT_CANDIDATE_FEATURE_COUNT
            new_navigation_end = new_navigation_start + NAVIGATION_FEATURE_COUNT
            self.assertTrue(torch.equal(
                new_weight[:, :old_navigation_start],
                old_weight[:, :old_navigation_start],
            ))
            self.assertTrue(torch.equal(
                new_weight[:, old_navigation_start:new_navigation_start],
                torch.zeros_like(new_weight[:, old_navigation_start:new_navigation_start]),
            ))
            self.assertTrue(torch.equal(
                new_weight[:, new_navigation_start:new_navigation_end],
                old_weight[:, old_navigation_start:old_navigation_end],
            ))
            self.assertTrue(torch.equal(
                new_weight[:, LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT:LEGACY_V12_OBSERVATION_SIZE],
                old_weight[:, -MEMORY_FEATURE_COUNT:],
            ))

            for name in LEGACY_V9_ACTION_NAMES:
                old_index = LEGACY_V9_ACTION_NAMES.index(name)
                new_index = ACTION_NAMES.index(name)
                self.assertTrue(torch.equal(
                    migrated.model.policy_head.weight[new_index],
                    old_model.policy_head.weight[old_index],
                ))
                self.assertEqual(
                    float(migrated.model.policy_head.bias[new_index].detach()),
                    2.5,
                )
            place_index = ACTION_NAMES.index("place_block")
            self.assertTrue(torch.equal(
                migrated.model.policy_head.weight[place_index],
                torch.zeros_like(migrated.model.policy_head.weight[place_index]),
            ))
            self.assertEqual(float(migrated.model.policy_head.bias[place_index].detach()), 0.0)

    def test_legacy_v9_trained_checkpoint_resets_optimizer_and_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "minebrain_actor_critic_v13.pt"
            trained_v9 = root / "minebrain_ppo_v9.pt"
            migrated_v10 = root / "minebrain_ppo_v13.pt"
            old_model = ActorCritic(
                observation_size=LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
            )
            with torch.no_grad():
                old_model.policy_head.weight.fill_(1.0)
                old_model.policy_head.bias.fill_(1.0)
            torch.save(
                {
                    "model_version": 9,
                    "observation_size": LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
                    "observation_schema_version": 8,
                    "action_names": LEGACY_V9_ACTION_NAMES,
                    "trained": True,
                    "model_state_dict": legacy_action_state(old_model),
                    "training_state": {"legacy_optimizer": True},
                },
                trained_v9,
            )

            agent = BrainAgent(
                seed=39,
                checkpoint_path=baseline,
                trained_checkpoint_path=migrated_v10,
            )
            self.assertEqual(agent.checkpoint_status, "loaded_trained")
            self.assertTrue(trained_v9.exists())
            self.assertTrue(migrated_v10.exists())
            migrated_payload = torch.load(
                migrated_v10, map_location="cpu", weights_only=True
            )
            self.assertEqual(migrated_payload["model_version"], 13)
            self.assertNotIn("legacy_optimizer", migrated_payload["training_state"])
            self.assertEqual(agent.trainer.update_count, 0)

            original_payload = torch.load(
                trained_v9, map_location="cpu", weights_only=True
            )
            self.assertEqual(original_payload["model_version"], 9)
            self.assertEqual(tuple(original_payload["action_names"]), LEGACY_V9_ACTION_NAMES)

            old_count = len(LEGACY_V9_ACTION_NAMES)
            self.assertTrue(torch.equal(
                agent.model.policy_head.weight[:old_count],
                old_model.policy_head.weight[:old_count],
            ))
            self.assertTrue(torch.equal(
                agent.model.policy_head.weight[old_count],
                torch.zeros_like(agent.model.policy_head.weight[old_count]),
            ))

    def test_legacy_v8_trained_checkpoint_resets_optimizer_and_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "minebrain_actor_critic_v13.pt"
            trained_v8 = root / "minebrain_ppo_v8.pt"
            migrated_v9 = root / "minebrain_ppo_v13.pt"
            old_model = ActorCritic(
                observation_size=LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
            )
            with torch.no_grad():
                old_model.policy_head.weight.fill_(1.0)
                old_model.policy_head.bias.fill_(1.0)
                old_model.parameter_heads["entity_index"].weight.fill_(1.0)
                old_model.parameter_heads["entity_index"].bias.fill_(1.0)
            torch.save(
                {
                    "model_version": 8,
                    "observation_size": LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT,
                    "observation_schema_version": 8,
                    "action_names": LEGACY_V8_ACTION_NAMES,
                    "trained": True,
                    "model_state_dict": legacy_action_state(old_model),
                    "training_state": {"legacy_optimizer": True},
                },
                trained_v8,
            )

            agent = BrainAgent(
                seed=31,
                checkpoint_path=baseline,
                trained_checkpoint_path=migrated_v9,
            )
            self.assertEqual(agent.checkpoint_status, "loaded_trained")
            self.assertTrue(trained_v8.exists())
            self.assertTrue(migrated_v9.exists())
            migrated_payload = torch.load(
                migrated_v9, map_location="cpu", weights_only=True
            )
            self.assertEqual(migrated_payload["model_version"], 13)
            self.assertNotIn("legacy_optimizer", migrated_payload["training_state"])
            self.assertEqual(agent.trainer.update_count, 0)
            original_payload = torch.load(
                trained_v8, map_location="cpu", weights_only=True
            )
            self.assertEqual(tuple(original_payload["action_names"]), LEGACY_V8_ACTION_NAMES)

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
