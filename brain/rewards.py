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
      up to -0.10 per decision while health is below 10
      up to -0.06 per decision while hunger is below 6
      -8.00 on death

    The first observed cell receives no discovery reward. Low-state costs provide
    feedback even when health or hunger remains low without falling further. These
    are learning signals, not hard-coded action commands.
    """

    CELL_SIZE = 4.0
    DISCOVERY_REWARD = 1.0
    STEP_COST = 0.01
    HEALTH_LOSS_COST = 0.10
    HUNGER_LOSS_COST = 0.02
    LOW_HEALTH_THRESHOLD = 10.0
    LOW_HUNGER_THRESHOLD = 6.0
    LOW_HEALTH_STEP_COST = 0.10
    LOW_HUNGER_STEP_COST = 0.06
    DEATH_PENALTY = 8.0
    def __init__(self, *, discovery_reward: float = DISCOVERY_REWARD) -> None:
        if (
            isinstance(discovery_reward, bool)
            or not isinstance(discovery_reward, (int, float))
            or not math.isfinite(float(discovery_reward))
            or float(discovery_reward) < 0.0
            or float(discovery_reward) > 1000.0
        ):
            raise ValueError("discovery_reward must be finite and between 0 and 1000.")
        self.discovery_reward = float(discovery_reward)
        self.visited_cells: set[tuple[int, int]] = set()
        self.initialized = False

    @staticmethod
    def _valid_scalar(value: Any) -> bool:
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(float(value))
        )

    def _cell(self, observation: dict[str, Any]) -> tuple[int, int]:
        position = observation.get("position")
        if not isinstance(position, dict):
            position = {}
        x = position.get("x", 0.0)
        z = position.get("z", 0.0)
        if not self._valid_scalar(x):
            x = 0.0
        if not self._valid_scalar(z):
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

    def observe_event(
        self,
        event: dict[str, Any],
        *,
        expected_observation_sequence: int | None,
    ) -> None:
        """Keep action telemetry separate from intrinsic reward.

        A command succeeding is not inherently good: the selected action may
        have had a poor consequence. Reward is derived from observed state
        changes and terminal outcomes, never from the action's name or status.
        """
        return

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
            "low_health_state": 0.0,
            "low_hunger_state": 0.0,
            "task_outcome": 0.0,
        }

        cell = self._cell(current)
        if cell not in self.visited_cells:
            self.visited_cells.add(cell)
            reward += self.discovery_reward
            components["discovery"] = self.discovery_reward

        old_health = previous.get("health")
        new_health = current.get("health")
        if self._valid_scalar(old_health) and self._valid_scalar(new_health):
            loss = max(0.0, float(old_health) - float(new_health))
            penalty = -self.HEALTH_LOSS_COST * loss
            reward += penalty
            components["health_loss"] = penalty

        old_hunger = previous.get("hunger")
        new_hunger = current.get("hunger")
        if self._valid_scalar(old_hunger) and self._valid_scalar(new_hunger):
            loss = max(0.0, float(old_hunger) - float(new_hunger))
            penalty = -self.HUNGER_LOSS_COST * loss
            reward += penalty
            components["hunger_loss"] = penalty

        # Penalize remaining in a dangerous state, not only the transition
        # that caused health or hunger to decrease. This does not choose actions.
        if self._valid_scalar(new_health):
            risk = max(
                0.0,
                min(1.0, (self.LOW_HEALTH_THRESHOLD - float(new_health))
                    / self.LOW_HEALTH_THRESHOLD),
            )
            penalty = -self.LOW_HEALTH_STEP_COST * risk
            reward += penalty
            components["low_health_state"] = penalty

        if self._valid_scalar(new_hunger):
            risk = max(
                0.0,
                min(1.0, (self.LOW_HUNGER_THRESHOLD - float(new_hunger))
                    / self.LOW_HUNGER_THRESHOLD),
            )
            penalty = -self.LOW_HUNGER_STEP_COST * risk
            reward += penalty
            components["low_hunger_state"] = penalty

        return reward, components

    def terminal_reward(self, event_type: str) -> tuple[float, dict[str, float]]:
        if event_type == "death":
            penalty = -self.DEATH_PENALTY
            return penalty, {"death": penalty}
        return 0.0, {"terminal": 0.0}
