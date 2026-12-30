"""Tests for the explicit spatial exploration reward."""
from __future__ import annotations

import unittest

from brain.rewards import ExplorationReward


class ExplorationRewardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reward = ExplorationReward()

    @staticmethod
    def observation(x: float, z: float, health: float = 20, hunger: int = 20):
        return {
            "position": {"x": x, "y": 64, "z": z},
            "health": health,
            "hunger": hunger,
        }

    def test_starting_cell_has_no_free_reward(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_initial(start)
        value, components = self.reward.step_reward(
            start, self.observation(1, 1)
        )
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["discovery"], 0.0)

    def test_new_four_by_four_cell_is_rewarded_once(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_initial(start)

        first_visit, components = self.reward.step_reward(
            start, self.observation(4.1, 0)
        )
        repeat_visit, repeat_components = self.reward.step_reward(
            self.observation(4.1, 0), self.observation(5.0, 1)
        )

        self.assertAlmostEqual(first_visit, 0.99)
        self.assertEqual(components["discovery"], 1.0)
        self.assertAlmostEqual(repeat_visit, -0.01)
        self.assertEqual(repeat_components["discovery"], 0.0)

    def test_health_and_hunger_losses_are_penalized(self) -> None:
        value, components = self.reward.step_reward(
            self.observation(0, 0, health=20, hunger=20),
            self.observation(0, 0, health=18, hunger=19),
        )
        self.assertAlmostEqual(value, -0.23)
        self.assertAlmostEqual(components["health_loss"], -0.2)
        self.assertAlmostEqual(components["hunger_loss"], -0.02)

    def test_successful_action_labels_do_not_receive_intrinsic_reward(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_initial(start)
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "craft_item",
            "success": True,
            "observation_sequence": 7,
        }, expected_observation_sequence=7)
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, -0.01)
        self.assertAlmostEqual(components["task_outcome"], 0.0)

    def test_user_or_scheduled_actions_do_not_train_the_neural_policy(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "user_command",
            "action_name": "craft_item",
            "success": True,
            "observation_sequence": 7,
        }, expected_observation_sequence=7)
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "unsupported_action",
            "success": True,
            "observation_sequence": 7,
        }, expected_observation_sequence=7)
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["task_outcome"], 0.0)

    def test_selecting_a_curiosity_question_does_not_receive_task_reward(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "investigate",
            "success": True,
            "observation_sequence": 8,
        }, expected_observation_sequence=8)
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(0, 0))
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["task_outcome"], 0.0)

    def test_failed_action_label_does_not_receive_intrinsic_penalty(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "gather_resource",
            "success": False,
            "observation_sequence": 7,
        }, expected_observation_sequence=7)
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, -0.01)
        self.assertAlmostEqual(components["task_outcome"], 0.0)

    def test_stale_action_outcome_is_not_attached_to_a_later_decision(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "craft_item",
            "success": True,
            "observation_sequence": 10,
        }, expected_observation_sequence=11)
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(0, 0))
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["task_outcome"], 0.0)

    def test_low_health_and_hunger_are_penalized_even_without_further_loss(self) -> None:
        low_state = self.observation(0, 0, health=5, hunger=3)
        value, components = self.reward.step_reward(low_state, low_state)
        self.assertAlmostEqual(components["low_health_state"], -0.05)
        self.assertAlmostEqual(components["low_hunger_state"], -0.03)
        self.assertAlmostEqual(value, -0.09)

    def test_healthy_state_does_not_receive_low_state_penalties(self) -> None:
        healthy = self.observation(0, 0, health=20, hunger=20)
        value, components = self.reward.step_reward(healthy, healthy)
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["low_health_state"], 0.0)
        self.assertEqual(components["low_hunger_state"], 0.0)

    def test_matching_policy_movement_stall_receives_one_ppo_penalty(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_initial(start)
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "action_name": "forward_jump",
            "movement_group": "forward",
            "observation_sequence": 21,
            "consecutive_no_progress_samples": 3,
        }, expected_observation_sequence=21)

        value, components = self.reward.step_reward(
            start, self.observation(0, 0), observation_sequence=21
        )
        self.assertAlmostEqual(value, -0.21)
        self.assertAlmostEqual(components["movement_stall"], -0.20)

        next_value, next_components = self.reward.step_reward(
            start, self.observation(0, 0), observation_sequence=22
        )
        self.assertAlmostEqual(next_value, -0.01)
        self.assertAlmostEqual(next_components["movement_stall"], 0.0)

    def test_stale_or_unmatched_movement_stall_does_not_penalize_current_transition(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "observation_sequence": 30,
        }, expected_observation_sequence=31)
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "observation_sequence": True,
        }, expected_observation_sequence=1)
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "observation_sequence": 31,
        }, expected_observation_sequence=True)

        value, components = self.reward.step_reward(
            start, self.observation(0, 0), observation_sequence=31
        )
        self.assertAlmostEqual(value, -0.01)
        self.assertAlmostEqual(components["movement_stall"], 0.0)

    def test_movement_stall_penalty_is_not_applied_to_wrong_transition(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "observation_sequence": 41,
        }, expected_observation_sequence=41)

        wrong_value, wrong_components = self.reward.step_reward(
            start, self.observation(0, 0), observation_sequence=42
        )
        self.assertAlmostEqual(wrong_value, -0.01)
        self.assertAlmostEqual(wrong_components["movement_stall"], 0.0)

        matching_value, matching_components = self.reward.step_reward(
            start, self.observation(0, 0), observation_sequence=41
        )
        self.assertAlmostEqual(matching_value, -0.21)
        self.assertAlmostEqual(matching_components["movement_stall"], -0.20)

    def test_pending_movement_stall_is_consumed_when_death_ends_transition(self) -> None:
        self.reward.observe_event({
            "event_type": "policy_movement_stalled",
            "observation_sequence": 51,
        }, expected_observation_sequence=51)

        value, components = self.reward.terminal_reward(
            "death", observation_sequence=51
        )
        self.assertAlmostEqual(value, -8.20)
        self.assertAlmostEqual(components["death"], -8.0)
        self.assertAlmostEqual(components["movement_stall"], -0.20)

        next_value, next_components = self.reward.step_reward(
            self.observation(0, 0), self.observation(0, 0), observation_sequence=52
        )
        self.assertAlmostEqual(next_value, -0.01)
        self.assertAlmostEqual(next_components["movement_stall"], 0.0)

    def test_death_has_terminal_penalty(self) -> None:
        value, components = self.reward.terminal_reward("death")
        self.assertEqual(value, -8.0)
        self.assertEqual(components["death"], -8.0)


if __name__ == "__main__":
    unittest.main()
