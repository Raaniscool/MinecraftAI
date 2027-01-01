from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import torch

from brain.actions import ACTION_NAMES, build_action_masks
from brain.agent import BrainAgent
from brain.encoder import (
    CANDIDATE_FEATURE_COUNT,
    LEGACY_CANDIDATE_FEATURE_COUNT,
    PLACEMENT_CANDIDATE_FEATURE_COUNT,
    PLACEMENT_FEATURES_PER_TARGET,
    PLACEMENT_TARGET_COUNT,
    CURIOSITY_FEATURE_COUNT,
    ENTITY_FEATURES_PER_TARGET,
    RESERVED_LEGACY_ENTITY_FEATURE_COUNT,
    MEMORY_FEATURE_COUNT,
    NAVIGATION_FEATURE_COUNT,
    NEARBY_ENTITY_COUNT,
    PERCEPTION_FEATURE_COUNT,
    FLUID_FEATURE_COUNT,
    STATUS_EFFECT_FEATURE_COUNT,
    DAMAGE_SOURCE_FEATURE_COUNT,
    LEGACY_V12_OBSERVATION_SIZE,
    OBSERVATION_SCHEMA_VERSION,
    OBSERVATION_SIZE,
    WINDOW_META_FEATURES,
    encode_observation,
)
from brain.model import ActorCritic
from memory.store import (
    SCHEMA_VERSION,
    open_database,
    record_decision,
    record_message,
    record_transition,
)


def make_observation(*, window_open: bool = True) -> dict:
    inventory_slots = [
        {"slot": index, "item": None}
        for index in range(46)
    ]
    inventory_slots[36] = {
        "slot": 36,
        "item": {
            "name": "oak_planks",
            "type": 5,
            "count": 8,
            "durability_used": None,
            "max_durability": None,
        },
    }
    inventory_slots[5] = {
        "slot": 5,
        "item": {"name": "leather_helmet", "type": 298, "count": 1},
    }
    inventory_slots[37] = {
        "slot": 37,
        "item": {"name": "bread", "type": 297, "count": 2, "is_food": True},
    }
    inventory_slots[45] = {
        "slot": 45,
        "item": {"name": "oak_planks", "type": 5, "count": 4},
    }

    candidates = [
        {
            "index": 0,
            "block_name": "chest",
            "block_type": 54,
            "group": "storage",
            "implemented": True,
            "available_operation": "open_container",
            "position": {"x": 2, "y": 64, "z": 0},
            "distance": 2.0,
        },
        {
            "index": 1,
            "block_name": "loom",
            "block_type": 500,
            "group": "workstation",
            "implemented": False,
            "available_operation": None,
            "position": {"x": 3, "y": 64, "z": 0},
            "distance": 3.0,
        },
        {
            "index": 2,
            "block_name": "stone_button",
            "block_type": 77,
            "group": "redstone",
            "implemented": True,
            "available_operation": "activate_block",
            "position": {"x": 2, "y": 64, "z": 1},
            "distance": 2.2,
        },
    ]

    window_slots = [
        {"slot": index, "item": None}
        for index in range(63 if window_open else 0)
    ]
    if window_open:
        window_slots[0] = {
            "slot": 0,
            "item": {"name": "cobblestone", "type": 4, "count": 12},
        }

    return {
        "health": 20,
        "hunger": 10,
        "orientation": {"yaw": 0.2},
        "position": {"x": 1.0, "y": 72.0, "z": 1.0},
        "velocity": {"x": 0.01, "y": -0.12, "z": -0.02},
        "on_ground": True,
        "nearby_entities": [
            {
                "entity_id": 33,
                "entity_type_id": 120,
                "name": "villager",
                "type": "mob",
                "position": {"x": 2.0, "y": 64.0, "z": 1.0},
                "distance": 2.0,
                "interactable": True,
            },
            {
                "entity_id": 99,
                "entity_type_id": 54,
                "name": "zombie",
                "type": "mob",
                "position": {"x": 3.0, "y": 64.0, "z": 1.0},
                "distance": 2.0,
                "interactable": False,
            }
        ],
        "environment": {
            "block_below": "grass_block",
            "block_below_type_id": 2,
            "is_in_water": False,
            "is_underwater": False,
            "nearby_water_fraction": 0.0,
            "is_in_lava": False,
            "eyes_in_lava": False,
            "nearby_lava_fraction": 0.0,
            "fluid_sample_coverage": 1.0,
        },
        "status_effects": [],
        "recent_damage_sources": [],
        "crafting": {
            "available": True,
            "candidates": [{
                "output": "oak_planks", "output_id": 5, "current_count": 8,
                "already_known": False, "requires_table": False,
                "ingredient_count": 1, "craftable": True,
            }],
        },
        "block_autonomy": {
            "available": True,
            "candidates": [{
                "block_name": "oak_log", "block_type": 17, "category": "wood_raw",
                "position": {"x": 3.0, "y": 64.0, "z": 1.0},
                "distance": 2.0, "has_compatible_tool": True,
            }],
        },
        "placement": {
            "candidates": [{
                "index": 0,
                "target_position": {"x": 2.0, "y": 72.0, "z": 1.0},
                "support_position": {"x": 1.0, "y": 72.0, "z": 1.0},
                "support_block_name": "stone",
                "support_block_type": 1,
                "face_vector": {"x": 1, "y": 0, "z": 0},
                "distance": 1.0,
            }],
            "inventory_candidates": [
                {"slot": 36, "item_name": "oak_planks", "item_type": 5, "count": 8},
                {"slot": 45, "item_name": "oak_planks", "item_type": 5, "count": 4},
            ],
        },
        "navigation": {
            "paths": {
                "forward": {"status": "clear", "distance": None},
                "left": {"status": "step_up", "distance": 1.25},
                "right": {"status": "blocked", "distance": 1.25},
                "back": {"status": "drop", "distance": 2.25},
            },
            "entity_count": 2,
            "nearest_entity": {
                "entity_id": 33,
                "entity_type_id": 120,
                "name": "villager",
                "position": {"x": 2.0, "y": 64.0, "z": 1.0},
                "distance": 2.0,
            },
        },
        "curiosity": {
            "novelty_score": 3.0,
            "open_question_count": 2,
            "new_block_types": ["stone"],
            "new_entity_types": ["villager"],
            "new_item_types": ["oak_log"],
            "questions": [{
                "id": "block:stone", "kind": "block", "subject": "stone",
                "question": "What can I learn?", "attempts": 0,
                "evidence": [], "status": "open", "subject_type_id": 1,
            }],
        },
        "inventory": {
            "selected_hotbar_slot": 0,
            "slots": inventory_slots,
            "equipment": {
                "main_hand": None,
                "helmet": {"name": "leather_helmet", "type": 298, "count": 1},
                "chestplate": None,
                "leggings": None,
                "boots": None,
                "offhand": {"name": "oak_planks", "type": 5, "count": 4},
            },
        },
        "interaction": {
            "candidates": candidates,
            "window": {
                "is_open": window_open,
                "window_id": 2 if window_open else None,
                "window_type": "chest" if window_open else None,
                "slot_count": len(window_slots),
                "cursor_item": None,
                "slots": window_slots,
            },
        },
    }


class InteractionPolicyTests(unittest.TestCase):
    def test_schema_v10_encodes_placement_navigation_candidates_entities_inventory_and_window(self) -> None:
        observation = make_observation()
        encoded = encode_observation(observation)

        self.assertEqual(OBSERVATION_SCHEMA_VERSION, 10)
        self.assertEqual(len(encoded), OBSERVATION_SIZE)
        inventory_start = 12 + NEARBY_ENTITY_COUNT * ENTITY_FEATURES_PER_TARGET
        window_metadata_start = (
            len(encoded) - PERCEPTION_FEATURE_COUNT - MEMORY_FEATURE_COUNT - NAVIGATION_FEATURE_COUNT - CANDIDATE_FEATURE_COUNT - CURIOSITY_FEATURE_COUNT - RESERVED_LEGACY_ENTITY_FEATURE_COUNT - WINDOW_META_FEATURES
        )
        reserved_entity_features_start = window_metadata_start + WINDOW_META_FEATURES
        reserved_entity_features_end = (
            reserved_entity_features_start + RESERVED_LEGACY_ENTITY_FEATURE_COUNT
        )
        self.assertGreater(encoded[inventory_start + 36 * 3], 0.0)
        self.assertGreater(encoded[window_metadata_start], 0.0)
        self.assertEqual(
            encoded[reserved_entity_features_start:reserved_entity_features_end],
            [0.0] * RESERVED_LEGACY_ENTITY_FEATURE_COUNT,
        )
        candidate_start = len(encoded) - PERCEPTION_FEATURE_COUNT - MEMORY_FEATURE_COUNT - NAVIGATION_FEATURE_COUNT - CANDIDATE_FEATURE_COUNT
        candidate_end = candidate_start + CANDIDATE_FEATURE_COUNT
        self.assertTrue(any(value != 0.0 for value in encoded[candidate_start:candidate_end]))
        legacy_candidate_end = candidate_start + LEGACY_CANDIDATE_FEATURE_COUNT
        placement_start = legacy_candidate_end
        placement_end = placement_start + PLACEMENT_CANDIDATE_FEATURE_COUNT
        self.assertEqual(
            placement_end - placement_start,
            PLACEMENT_TARGET_COUNT * PLACEMENT_FEATURES_PER_TARGET,
        )
        self.assertTrue(any(value != 0.0 for value in encoded[placement_start:placement_end]))
        navigation_start = len(encoded) - PERCEPTION_FEATURE_COUNT - MEMORY_FEATURE_COUNT - NAVIGATION_FEATURE_COUNT
        self.assertEqual(encoded[navigation_start + 3], 1.0)
        self.assertEqual(encoded[navigation_start + 3 + 7 + 1], 1.0)
        self.assertEqual(encoded[navigation_start + 3 + 2 * 7 + 2], 1.0)
        self.assertEqual(encoded[navigation_start + 3 + 3 * 7 + 3], 1.0)
        self.assertNotEqual(encoded[navigation_start], 0.0)
        self.assertNotEqual(encoded[navigation_start + 1], 0.0)
        self.assertNotEqual(encoded[navigation_start + 2], 0.0)
        self.assertTrue(all(math.isfinite(value) for value in encoded))
        self.assertEqual(PERCEPTION_FEATURE_COUNT,
                         FLUID_FEATURE_COUNT + STATUS_EFFECT_FEATURE_COUNT + DAMAGE_SOURCE_FEATURE_COUNT)

    def test_fluid_status_effect_and_damage_evidence_are_encoded_without_action_rules(self) -> None:
        observation = make_observation(window_open=False)
        observation["environment"].update({
            "is_in_water": True,
            "is_underwater": True,
            "nearby_water_fraction": 0.75,
            "is_in_lava": False,
            "eyes_in_lava": False,
            "nearby_lava_fraction": 0.0,
            "fluid_sample_coverage": 1.0,
        })
        observation["status_effects"] = [
            {"id": 19, "name": "poison", "amplifier": 1, "duration": 600}
        ]
        observation["recent_damage_sources"] = [
            {"name": "zombie", "entity_type_id": 54, "type": "mob",
             "username": None, "age_ms": 1200}
        ]

        encoded = encode_observation(observation)
        perception_start = len(encoded) - PERCEPTION_FEATURE_COUNT
        fluid_start = perception_start
        status_start = fluid_start + FLUID_FEATURE_COUNT
        damage_start = status_start + STATUS_EFFECT_FEATURE_COUNT

        self.assertEqual(encoded[fluid_start:fluid_start + FLUID_FEATURE_COUNT],
                         [1.0, 1.0, 0.75, 0.0, 0.0, 0.0, 1.0])
        self.assertAlmostEqual(encoded[status_start], 19 / 256)
        self.assertAlmostEqual(encoded[status_start + 1], 1 / 5)
        self.assertAlmostEqual(encoded[status_start + 2], 600 / 12000)
        self.assertAlmostEqual(encoded[damage_start], 54 / 2048)
        self.assertAlmostEqual(encoded[damage_start + 1], 1200 / 6000)
        self.assertEqual(encoded[damage_start + 2], 0.0)

        dry_observation = make_observation(window_open=False)
        dry_encoded = encode_observation(dry_observation)
        self.assertNotEqual(encoded[fluid_start:fluid_start + FLUID_FEATURE_COUNT],
                            dry_encoded[fluid_start:fluid_start + FLUID_FEATURE_COUNT])

        # Perception adds evidence only. It must not change which actions are available.
        self.assertEqual(
            build_action_masks(observation)["action"],
            build_action_masks(dry_observation)["action"],
        )

    def test_v12_checkpoint_migration_appends_zero_initialized_perception_inputs(self) -> None:
        from brain.agent import BrainAgent, MODEL_VERSION
        from brain.model import ActorCritic

        old_model = ActorCritic(observation_size=LEGACY_V12_OBSERVATION_SIZE)
        checkpoint = {
            "model_version": 12,
            "observation_size": LEGACY_V12_OBSERVATION_SIZE,
            "observation_schema_version": 9,
            "action_names": ACTION_NAMES,
            "model_state_dict": old_model.state_dict(),
        }
        migrated = object.__new__(BrainAgent)._validate_checkpoint(
            checkpoint, "v12 test checkpoint"
        )
        old_weight = checkpoint["model_state_dict"]["trunk.0.weight"]
        new_weight = migrated["model_state_dict"]["trunk.0.weight"]

        self.assertEqual(migrated["model_version"], MODEL_VERSION)
        self.assertEqual(migrated["observation_size"], OBSERVATION_SIZE)
        self.assertTrue(torch.equal(new_weight[:, :LEGACY_V12_OBSERVATION_SIZE], old_weight))
        self.assertTrue(torch.equal(
            new_weight[:, LEGACY_V12_OBSERVATION_SIZE:],
            torch.zeros_like(new_weight[:, LEGACY_V12_OBSERVATION_SIZE:])
        ))

    def test_action_masks_follow_only_current_observed_affordances(self) -> None:
        masks = build_action_masks(make_observation(window_open=True))

        self.assertFalse(masks["action"][ACTION_NAMES.index("open_interactable")])
        self.assertTrue(masks["target_index"][0])
        self.assertFalse(masks["target_index"][1])
        self.assertTrue(masks["action"][ACTION_NAMES.index("window_click")])
        self.assertTrue(masks["window_slot"][62])
        self.assertFalse(masks["window_slot"][63])
        self.assertTrue(masks["action"][ACTION_NAMES.index("window_close")])
        self.assertTrue(masks["inventory_slot"][36])
        self.assertTrue(masks["action"][ACTION_NAMES.index("inventory_equip")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("inventory_unequip")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("activate_block")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("interact_entity")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("craft_item")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("gather_resource")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("investigate")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("eat_food")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("attack_entity")])
        self.assertFalse(masks["action"][ACTION_NAMES.index("place_block")])

        movement_actions = (
            "forward", "backward", "strafe_left", "strafe_right",
            "jump", "forward_jump", "look_left", "look_right",
            "look_up", "look_down", "sneak_forward", "sprint_forward",
            "sneak", "backward_jump", "sneak_backward", "sneak_left",
            "sneak_right", "sprint_left", "sprint_right", "sprint_jump",
            "swim_up", "swim_down",
        )
        for action_name in movement_actions:
            with self.subTest(action=action_name):
                self.assertFalse(masks["action"][ACTION_NAMES.index(action_name)])

        for action_name in (
            "idle", "window_click", "window_close",
            "inventory_select_hotbar", "inventory_equip", "inventory_unequip",
        ):
            with self.subTest(action=action_name):
                self.assertTrue(masks["action"][ACTION_NAMES.index(action_name)])

    def test_open_action_mask_accepts_implemented_workstation_adapters(self) -> None:
        observation = make_observation(window_open=False)
        observation["interaction"]["candidates"][1].update({
            "implemented": True,
            "available_operation": "open_block",
        })

        masks = build_action_masks(observation)
        self.assertTrue(masks["action"][ACTION_NAMES.index("open_interactable")])
        self.assertTrue(masks["target_index"][1])

    def test_closed_window_exposes_player_inventory_slots_only(self) -> None:
        masks = build_action_masks(make_observation(window_open=False))

        self.assertFalse(masks["action"][ACTION_NAMES.index("window_close")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("open_interactable")])
        self.assertTrue(masks["window_slot"][45])
        self.assertFalse(masks["window_slot"][46])
        self.assertTrue(masks["action"][ACTION_NAMES.index("window_click")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("activate_block")])
        self.assertTrue(masks["activate_target_index"][2])
        self.assertTrue(masks["action"][ACTION_NAMES.index("interact_entity")])
        self.assertTrue(masks["entity_index"][0])
        self.assertTrue(masks["action"][ACTION_NAMES.index("craft_item")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("gather_resource")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("investigate")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("eat_food")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("attack_entity")])
        self.assertTrue(masks["action"][ACTION_NAMES.index("place_block")])

        placement_masks = build_action_masks(
            make_observation(window_open=False), action_name="place_block"
        )
        self.assertTrue(placement_masks["target_index"][0])
        self.assertTrue(placement_masks["inventory_slot"][36])
        self.assertFalse(placement_masks["inventory_slot"][37])
        self.assertTrue(placement_masks["inventory_slot"][45])

    def test_placement_mask_rejects_invalid_geometry_and_stale_inventory_identity(self) -> None:
        observation = make_observation(window_open=False)
        observation["placement"]["candidates"][0]["face_vector"] = {
            "x": 1, "y": 1, "z": 0,
        }
        masks = build_action_masks(observation)
        self.assertFalse(masks["action"][ACTION_NAMES.index("place_block")])
        placement = build_action_masks(observation, action_name="place_block")
        self.assertFalse(placement["target_index"][0])

        observation = make_observation(window_open=False)
        observation["placement"]["inventory_candidates"][0]["item_type"] = 50
        masks = build_action_masks(observation)
        # Slot 36 is stale, but slot 45 still contains a valid block stack.
        # Placement must remain available through that independent candidate.
        self.assertTrue(masks["action"][ACTION_NAMES.index("place_block")])
        placement = build_action_masks(observation, action_name="place_block")
        self.assertFalse(placement["inventory_slot"][36])
        self.assertTrue(placement["inventory_slot"][45])

    def test_attack_target_mask_allows_mobs_and_excludes_players(self) -> None:
        observation = make_observation(window_open=False)
        observation["nearby_entities"][0]["type"] = "hostile"
        observation["nearby_entities"][1]["type"] = "animal"
        masks = build_action_masks(observation)
        self.assertTrue(masks["action"][ACTION_NAMES.index("attack_entity")])

        attack = build_action_masks(observation, action_name="attack_entity")
        self.assertTrue(attack["entity_index"][0])
        self.assertTrue(attack["entity_index"][1])

        observation["nearby_entities"][0]["username"] = "another-player"
        observation["nearby_entities"][0]["type"] = "player"
        attack = build_action_masks(observation, action_name="attack_entity")
        self.assertFalse(attack["entity_index"][0])
        self.assertTrue(attack["entity_index"][1])

        observation["nearby_entities"][1]["distance"] = 6.0
        masks = build_action_masks(observation)
        self.assertFalse(masks["action"][ACTION_NAMES.index("attack_entity")])

    def test_attack_target_mask_accepts_registry_living_mob_categories(self) -> None:
        entity_types = (
            "ambient",
            "animal",
            "hostile",
            "mob",
            "passive",
            "water_creature",
        )
        observation = make_observation(window_open=False)
        observation["nearby_entities"] = [
            {
                "entity_id": 500 + index,
                "entity_type_id": index + 1,
                "name": f"entity_{index}",
                "type": entity_type,
                "distance": 1.0 + index * 0.1,
                "interactable": False,
            }
            for index, entity_type in enumerate(entity_types)
        ]

        masks = build_action_masks(observation)
        attack = build_action_masks(observation, action_name="attack_entity")
        self.assertTrue(masks["action"][ACTION_NAMES.index("attack_entity")])
        self.assertEqual(attack["entity_index"][: len(entity_types)], [True] * len(entity_types))

    def test_attack_target_mask_rejects_non_mob_entities(self) -> None:
        for entity_type in (
            "object",
            "other",
            "player",
            "projectile",
            "living",
            None,
            [],
            {},
        ):
            with self.subTest(entity_type=entity_type):
                observation = make_observation(window_open=False)
                observation["nearby_entities"] = [{
                    "entity_id": 401,
                    "entity_type_id": 1,
                    "name": "unsupported_entity",
                    "type": entity_type,
                    "distance": 1.0,
                    "interactable": False,
                }]

                masks = build_action_masks(observation)
                attack = build_action_masks(observation, action_name="attack_entity")
                self.assertFalse(masks["action"][ACTION_NAMES.index("attack_entity")])
                self.assertFalse(attack["action"][ACTION_NAMES.index("attack_entity")])
                self.assertFalse(any(attack["entity_index"]))

    def test_policy_parameter_masks_expose_exact_targets_for_strategy_actions(self) -> None:
        observation = make_observation(window_open=False)

        craft = build_action_masks(observation, action_name="craft_item")
        gather = build_action_masks(observation, action_name="gather_resource")
        investigate = build_action_masks(observation, action_name="investigate")
        eat = build_action_masks(observation, action_name="eat_food")
        attack = build_action_masks(observation, action_name="attack_entity")
        placement = build_action_masks(observation, action_name="place_block")

        self.assertTrue(craft["target_index"][0])
        self.assertTrue(gather["target_index"][0])
        self.assertTrue(investigate["target_index"][0])
        self.assertTrue(eat["inventory_slot"][37])
        self.assertFalse(eat["inventory_slot"][36])
        self.assertTrue(attack["entity_index"][1])
        self.assertTrue(attack["entity_index"][0])
        self.assertTrue(placement["target_index"][0])
        self.assertTrue(placement["inventory_slot"][36])

    def test_food_action_availability_is_not_hardcoded_to_a_hunger_threshold(self) -> None:
        observation = make_observation(window_open=False)
        observation["hunger"] = 20

        masks = build_action_masks(observation)
        self.assertTrue(masks["action"][ACTION_NAMES.index("eat_food")])

    def test_movement_control_combinations_are_neural_policy_selectable(self) -> None:
        observation = make_observation(window_open=False)
        masks = build_action_masks(observation)
        movement_actions = ("sneak_forward", "sprint_forward", "sneak", "backward_jump", "sneak_backward", "sneak_left", "sneak_right", "sprint_left", "sprint_right", "sprint_jump", "look_up", "look_down", "swim_up", "swim_down")
        for action_name in movement_actions:
            with self.subTest(action=action_name):
                self.assertIn(action_name, ACTION_NAMES)
                self.assertTrue(masks["action"][ACTION_NAMES.index(action_name)])

    def test_model_outputs_factorized_action_and_parameter_logits(self) -> None:
        model = ActorCritic()
        observations = torch.zeros((2, OBSERVATION_SIZE), dtype=torch.float32)
        action_logits, values, parameter_logits = model.forward_with_parameters(
            observations
        )

        self.assertEqual(tuple(action_logits.shape), (2, len(ACTION_NAMES)))
        self.assertEqual(tuple(values.shape), (2,))
        self.assertEqual(tuple(parameter_logits["target_index"].shape), (2, 8))
        self.assertEqual(tuple(parameter_logits["window_slot"].shape), (2, 90))
        self.assertEqual(tuple(parameter_logits["inventory_slot"].shape), (2, 46))
        self.assertEqual(tuple(parameter_logits["mouse_button"].shape), (2, 2))
        self.assertEqual(tuple(parameter_logits["activate_target_index"].shape), (2, 8))
        self.assertEqual(tuple(parameter_logits["entity_index"].shape), (2, 8))

    def test_agent_chooses_a_valid_neural_container_target(self) -> None:
        observation = make_observation(window_open=False)
        with tempfile.TemporaryDirectory() as directory:
            agent = BrainAgent(
                seed=7,
                train=False,
                checkpoint_path=Path(directory) / "baseline.pt",
            )
            with torch.no_grad():
                agent.model.policy_head.weight.zero_()
                agent.model.policy_head.bias.fill_(-10.0)
                agent.model.policy_head.bias[ACTION_NAMES.index("open_interactable")] = 10.0
                for head in agent.model.parameter_heads.values():
                    head.weight.zero_()
                    head.bias.zero_()
                agent.model.parameter_heads["target_index"].bias[0] = 10.0

            decision = agent.choose_action(observation)
            self.assertEqual(decision["action_name"], "open_interactable")
            self.assertEqual(decision["action_parameters"], {"target_index": 0})
            self.assertEqual(decision["duration_ticks"], 1)

    def test_agent_can_choose_exact_placement_target_and_inventory_slot(self) -> None:
        observation = make_observation(window_open=False)
        with tempfile.TemporaryDirectory() as directory:
            agent = BrainAgent(
                seed=13,
                train=False,
                checkpoint_path=Path(directory) / "baseline.pt",
            )
            with torch.no_grad():
                agent.model.policy_head.weight.zero_()
                agent.model.policy_head.bias.fill_(-20.0)
                agent.model.policy_head.bias[ACTION_NAMES.index("place_block")] = 20.0

                for head in agent.model.parameter_heads.values():
                    head.weight.zero_()
                    head.bias.fill_(-20.0)
                agent.model.parameter_heads["target_index"].bias[0] = 20.0
                agent.model.parameter_heads["inventory_slot"].bias[45] = 20.0

            decision = agent.choose_action(observation)
            self.assertEqual(decision["action_name"], "place_block")
            self.assertEqual(
                decision["action_parameters"],
                {"target_index": 0, "inventory_slot": 45},
            )

    def test_place_block_is_unavailable_without_a_real_candidate_or_block_slot(self) -> None:
        observation = make_observation(window_open=False)
        masks = build_action_masks(observation)
        self.assertTrue(masks["action"][ACTION_NAMES.index("place_block")])

        observation["placement"]["inventory_candidates"] = []
        masks = build_action_masks(observation)
        self.assertFalse(masks["action"][ACTION_NAMES.index("place_block")])

        observation = make_observation(window_open=False)
        observation["placement"]["candidates"] = []
        masks = build_action_masks(observation)
        self.assertFalse(masks["action"][ACTION_NAMES.index("place_block")])

    def test_agent_and_ppo_train_a_parameterized_window_click(self) -> None:
        observation = make_observation(window_open=False)
        with tempfile.TemporaryDirectory() as directory:
            agent = BrainAgent(
                seed=11,
                train=True,
                checkpoint_path=Path(directory) / "baseline.pt",
                trained_checkpoint_path=Path(directory) / "trained.pt",
            )
            agent.trainer.rollout_size = 2
            with torch.no_grad():
                agent.model.policy_head.weight.zero_()
                agent.model.policy_head.bias.fill_(-10.0)
                agent.model.policy_head.bias[ACTION_NAMES.index("window_click")] = 10.0
                for head in agent.model.parameter_heads.values():
                    head.weight.zero_()
                    head.bias.zero_()
                agent.model.parameter_heads["window_slot"].bias[0] = 10.0
                agent.model.parameter_heads["mouse_button"].bias[0] = 10.0

            decisions = [agent.choose_action(observation) for _ in range(2)]
            self.assertTrue(all(d["action_name"] == "window_click" for d in decisions))
            self.assertTrue(all(
                d["action_parameters"] == {"window_slot": 0, "mouse_button": 0}
                for d in decisions
            ))

            metrics = None
            for decision in decisions:
                metrics = agent.add_transition({
                    "observation": observation,
                    "action_index": decision["action_index"],
                    "action_parameters": decision["action_parameters"],
                    "old_log_probability": decision["log_probability"],
                    "value_estimate": decision["value_estimate"],
                    "reward": 0.05,
                    "next_observation": observation,
                    "done": False,
                })

            self.assertIsNotNone(metrics)
            self.assertTrue(math.isfinite(metrics["policy_loss"]))
            self.assertTrue(math.isfinite(metrics["value_loss"]))
            self.assertTrue(Path(directory, "trained.pt").exists())

    def test_sqlite_persists_action_parameters_and_migrates_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "memory.sqlite3"
            connection = open_database(database_path)
            observation = make_observation(window_open=False)
            message = {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": "test-agent",
                "run_id": "test-run",
                "sequence": 1,
                "sent_at_ms": 1_800_000_000_000,
                "payload": observation,
            }
            record_message(connection, message)
            parameters = {"target_index": 0}
            record_decision(
                connection,
                "test-agent",
                "test-run",
                1,
                {
                    "action_name": "open_interactable",
                    "action_parameters": parameters,
                    "duration_ticks": 1,
                    "value_estimate": 0.0,
                    "probabilities": [1.0 / len(ACTION_NAMES)] * len(ACTION_NAMES),
                },
            )
            record_transition(
                connection,
                agent_id="test-agent",
                run_id="test-run",
                observation_sequence=1,
                next_observation_sequence=None,
                action_index=ACTION_NAMES.index("open_interactable"),
                action_name="open_interactable",
                action_parameters=parameters,
                old_log_probability=-1.0,
                value_estimate=0.0,
                reward=0.0,
                reward_components={},
                done=True,
            )
            decision_row = connection.execute(
                "SELECT action_parameters_json FROM decisions"
            ).fetchone()
            transition_row = connection.execute(
                "SELECT action_parameters_json FROM transitions"
            ).fetchone()
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            connection.close()

            self.assertEqual(decision_row[0], '{"target_index":0}')
            self.assertEqual(transition_row[0], '{"target_index":0}')
            self.assertEqual(version, SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
