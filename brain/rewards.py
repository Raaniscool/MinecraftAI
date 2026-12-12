"""Explicit reward definition for MINEBRAIN's first exploration experiment."""
from __future__ import annotations

import math
from typing import Any


class ExplorationReward:
    """Reward discovering new 4x4 X/Z cells, with small costs for inactivity and harm.

    Reward components per completed action:
      +1.00 once per newly visited 4x4 horizontal cell in this run
      -0.01 per decision step
      -0.10 per point of health lost
      -0.02 per point of hunger lost
      -2.00 on death

    The first observed cell is the starting cell and receives no discovery reward.
    This objective rewards geographic novelty, not survival mastery or task completion.
    """

    CELL_SIZE = 4.0
    DISCOVERY_REWARD = 1.0
    STEP_COST = 0.01
    HEALTH_LOSS_COST = 0.10
    HUNGER_LOSS_COST = 0.02
    DEATH_PENALTY = 2.0
    ACTION_REWARDS = {
        "gather_resource": 0.45,
        "craft_item": 0.55,
        "eat_food": 0.25,
        "investigate": 0.30,
        "interact_entity": 0.20,
        "attack_hostile": 0.10,
        "activate_block": 0.15,
        "open_interactable": 0.15,
        "window_click": 0.08,
        "window_close": 0.03,
        "inventory_equip": 0.05,
        "inventory_unequip": 0.02,
        "inventory_select_hotbar": 0.02,
    }
    MAX_PENDING_TASK_REWARD = 0.8

    def __init__(self) -> None:
        self.visited_cells: set[tuple[int, int]] = set()
        self.initialized = False
        self.pending_task_reward = 0.0

    def _cell(self, observation: dict[str, Any]) -> tuple[int, int]:
        position = observation.get("position")
        if not isinstance(position, dict):
            position = {}
        x = position.get("x", 0.0)
        z = position.get("z", 0.0)
        if not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            x = 0.0
        if not isinstance(z, (int, float)) or not math.isfinite(float(z)):
            z = 0.0
        return (
            math.floor(float(x) / self.CELL_SIZE),
            math.floor(float(z) / self.CELL_SIZE),
        )

    def observe_initial(self, observation: dict[str, Any]) -> None:
        """Register the spawn/initial tile without granting free reward."""
        if not self.initialized:
            self.visited_cells.add(self._cell(observation))
            self.initialized = True

    def observe_event(self, event: dict[str, Any]) -> None:
        """Attach verified neural-action outcomes to the next transition only."""
        if not isinstance(event, dict):
            return
        if event.get("event_type") != "neural_action_outcome":
            return
        if event.get("source") != "neural_policy":
            return

        action_name = event.get("action_name")
        base = self.ACTION_REWARDS.get(action_name)
        if base is None:
            return
        delta = base if event.get("success") is True else -min(0.08, base * 0.25)
        self.pending_task_reward = max(
            -0.2,
            min(self.MAX_PENDING_TASK_REWARD, self.pending_task_reward + delta),
        )

    def step_reward(
        self,
        previous: dict[str, Any],
        current: dict[str, Any],
    ) -> tuple[float, dict[str, float]]:
        self.observe_initial(previous)
        reward = -self.STEP_COST
        components = {
            "step_cost": -self.STEP_COST,
            "discovery": 0.0,
            "health_loss": 0.0,
            "hunger_loss": 0.0,
            "task_outcome": 0.0,
        }

        task_outcome = self.pending_task_reward
        self.pending_task_reward = 0.0
        reward += task_outcome
        components["task_outcome"] = task_outcome

        cell = self._cell(current)
        if cell not in self.visited_cells:
            self.visited_cells.add(cell)
            reward += self.DISCOVERY_REWARD
            components["discovery"] = self.DISCOVERY_REWARD

        old_health = previous.get("health")
        new_health = current.get("health")
        if (
            isinstance(old_health, (int, float))
            and isinstance(new_health, (int, float))
            and math.isfinite(float(old_health))
            and math.isfinite(float(new_health))
        ):
            loss = max(0.0, float(old_health) - float(new_health))
            penalty = -self.HEALTH_LOSS_COST * loss
            reward += penalty
            components["health_loss"] = penalty

        old_hunger = previous.get("hunger")
        new_hunger = current.get("hunger")
        if (
            isinstance(old_hunger, (int, float))
            and isinstance(new_hunger, (int, float))
            and math.isfinite(float(old_hunger))
            and math.isfinite(float(new_hunger))
        ):
            loss = max(0.0, float(old_hunger) - float(new_hunger))
            penalty = -self.HUNGER_LOSS_COST * loss
            reward += penalty
            components["hunger_loss"] = penalty

        return reward, components

    def terminal_reward(self, event_type: str) -> tuple[float, dict[str, float]]:
        task_outcome = self.pending_task_reward
        self.pending_task_reward = 0.0
        if event_type == "death":
            penalty = -self.DEATH_PENALTY
            return penalty + task_outcome, {
                "death": penalty,
                "task_outcome": task_outcome,
            }
        return task_outcome, {
            "terminal": 0.0,
            "task_outcome": task_outcome,
        }
