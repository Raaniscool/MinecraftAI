"""Explicit reward definition for MINEBRAIN's first exploration experiment."""
from __future__ import annotations

import math
from typing import Any


MOVEMENT_STALL_ACTIONS = frozenset({
    "forward", "forward_jump", "sneak_forward", "sprint_forward", "sprint_jump",
    "backward", "backward_jump", "sneak_backward",
    "strafe_left", "sneak_left", "strafe_right", "sneak_right",
    "sprint_left", "sprint_right",
})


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
    MOVEMENT_STALL_PENALTY = -0.20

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
        self._movement_stall_sequences: set[int] = set()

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
        expected_action_name: str | None = None,
    ) -> None:
        """Attach a measured movement stall only to its matching policy action."""
        if not isinstance(event, dict) or event.get("event_type") != "policy_movement_stalled":
            return
        sequence = event.get("observation_sequence")
        action_name = event.get("action_name")
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence < 1
            or isinstance(expected_observation_sequence, bool)
            or not isinstance(expected_observation_sequence, int)
            or sequence != expected_observation_sequence
            or not isinstance(expected_action_name, str)
            or action_name != expected_action_name
            or action_name not in MOVEMENT_STALL_ACTIONS
        ):
            return
        self._movement_stall_sequences.add(sequence)

    def discard_movement_stall(self, observation_sequence: int | None) -> None:
        """Discard feedback when its pending policy transition is overridden."""
        if (
            isinstance(observation_sequence, int)
            and not isinstance(observation_sequence, bool)
        ):
            self._movement_stall_sequences.discard(observation_sequence)

    def _take_movement_stall_penalty(self, observation_sequence: int | None) -> float:
        if (
            isinstance(observation_sequence, int)
            and not isinstance(observation_sequence, bool)
            and observation_sequence in self._movement_stall_sequences
        ):
            self._movement_stall_sequences.discard(observation_sequence)
            return self.MOVEMENT_STALL_PENALTY
        return 0.0

    def step_reward(
        self,
        previous: dict[str, Any],
        current: dict[str, Any],
        *,
        observation_sequence: int | None = None,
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
            "movement_stall": 0.0,
        }

        movement_stall = self._take_movement_stall_penalty(observation_sequence)
        if movement_stall:
            reward += movement_stall
            components["movement_stall"] = movement_stall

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

    def terminal_reward(
        self,
        event_type: str,
        *,
        observation_sequence: int | None = None,
    ) -> tuple[float, dict[str, float]]:
        # A clean run end is not an observed action outcome. Only death closes
        # a terminal transition with a measured movement-stall signal.
        if event_type == "death":
            penalty = -self.DEATH_PENALTY
            movement_stall = self._take_movement_stall_penalty(observation_sequence)
            return penalty + movement_stall, {
                "death": penalty,
                "movement_stall": movement_stall,
            }
        self.discard_movement_stall(observation_sequence)
        return 0.0, {"terminal": 0.0, "movement_stall": 0.0}
