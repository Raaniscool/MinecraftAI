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

    def test_verified_neural_actions_receive_bounded_task_reward(self) -> None:
        start = self.observation(0, 0)
        self.reward.observe_initial(start)
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "craft_item",
            "success": True,
        })
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, 0.54)
        self.assertAlmostEqual(components["task_outcome"], 0.55)

    def test_user_or_scheduled_actions_do_not_train_the_neural_policy(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "user_command",
            "action_name": "craft_item",
            "success": True,
        })
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "unsupported_action",
            "success": True,
        })
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, -0.01)
        self.assertEqual(components["task_outcome"], 0.0)

    def test_failed_neural_action_gets_small_penalty(self) -> None:
        self.reward.observe_event({
            "event_type": "neural_action_outcome",
            "source": "neural_policy",
            "action_name": "gather_resource",
            "success": False,
        })
        start = self.observation(0, 0)
        value, components = self.reward.step_reward(start, self.observation(1, 1))
        self.assertAlmostEqual(value, -0.1225)
        self.assertAlmostEqual(components["task_outcome"], -0.1125)

    def test_death_has_terminal_penalty(self) -> None:
        value, components = self.reward.terminal_reward("death")
        self.assertEqual(value, -2.0)
        self.assertEqual(components["death"], -2.0)


if __name__ == "__main__":
    unittest.main()
