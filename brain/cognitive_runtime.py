
"""Per-agent runtime for persistent predictive and intrinsic cognitive state.

The runtime observes completed transitions and exposes diagnostics. It never
selects actions, modifies rewards, or overrides the PPO policy.
"""
from __future__ import annotations

import math
from functools import wraps
from threading import RLock
from typing import Any

from brain.motivation import IntrinsicMotivationState
from brain.world_model import TransitionOutcomeModel
from memory.cognitive_state import (
    initialize_cognitive_state_schema,
    load_intrinsic_motivation_state,
    load_world_model_state,
    save_intrinsic_motivation_state,
    save_world_model_state,
)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _movement_distance(previous: dict[str, Any], current: dict[str, Any]) -> float | None:
    old = previous.get("position")
    new = current.get("position")
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    old_x, old_z = _finite(old.get("x")), _finite(old.get("z"))
    new_x, new_z = _finite(new.get("x")), _finite(new.get("z"))
    if None in (old_x, old_z, new_x, new_z):
        return None
    return math.hypot(new_x - old_x, new_z - old_z)


def _synchronized(method):
    """Serialize mutable per-agent state updates across request threads."""
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapped


MOTIVATION_PERSIST_EVERY_OBSERVATIONS = 16
WORLD_MODEL_PERSIST_EVERY_TRANSITIONS = 16


class CognitiveRuntime:
    """Load, update, and persist an agent's bounded cognitive side-channel state."""

    def __init__(self, connection: Any, agent_id: str) -> None:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("agent_id must be a non-empty string.")
        self.agent_id = agent_id.strip()
        self._lock = RLock()
        initialize_cognitive_state_schema(connection)

        loaded_world = load_world_model_state(connection, self.agent_id)
        if loaded_world is None:
            self.world_model = TransitionOutcomeModel()
            self.world_model_revision: int | None = None
        else:
            self.world_model, self.world_model_revision = loaded_world
        self._world_model_dirty = False
        self._world_model_transitions_since_save = 0

        loaded_motivation = load_intrinsic_motivation_state(connection, self.agent_id)
        if loaded_motivation is None:
            self.motivation = IntrinsicMotivationState()
            self.motivation_revision: int | None = None
        else:
            self.motivation, self.motivation_revision = loaded_motivation
        self._motivation_dirty = False
        self._motivation_observations_since_save = 0

    def _save_world_model_if_dirty(self, connection: Any) -> dict[str, Any] | None:
        if not self._world_model_dirty:
            return None
        saved = save_world_model_state(
            connection, self.agent_id, self.world_model,
            expected_revision=self.world_model_revision,
        )
        self.world_model_revision = int(saved["revision"])
        self._world_model_dirty = False
        self._world_model_transitions_since_save = 0
        return saved

    def _save_motivation_if_dirty(self, connection: Any) -> dict[str, Any] | None:
        if not self._motivation_dirty:
            return None
        saved = save_intrinsic_motivation_state(
            connection,
            self.agent_id,
            self.motivation,
            expected_revision=self.motivation_revision,
        )
        self.motivation_revision = int(saved["revision"])
        self._motivation_dirty = False
        self._motivation_observations_since_save = 0
        return saved

    @_synchronized
    def observe(self, connection: Any, observation: dict[str, Any]) -> dict[str, Any]:
        signals = self.motivation.observe(observation)
        self._motivation_dirty = True
        self._motivation_observations_since_save += 1
        if (
            self.motivation_revision is None
            or self._motivation_observations_since_save
            >= MOTIVATION_PERSIST_EVERY_OBSERVATIONS
        ):
            self._save_motivation_if_dirty(connection)
        return signals

    @_synchronized
    def flush(self, connection: Any) -> None:
        """Persist buffered cognitive state before a clean server shutdown."""
        self._save_world_model_if_dirty(connection)
        self._save_motivation_if_dirty(connection)

    @_synchronized
    def predict(self, observation: dict[str, Any], action_name: str) -> dict[str, Any] | None:
        return self.world_model.predict(observation, action_name)

    @_synchronized
    def complete_transition(
        self, connection: Any, previous: dict[str, Any], action_name: str,
        current: dict[str, Any], *, reward: float,
        policy_action_attempted: bool, death_observed: bool = False,
        prediction: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(policy_action_attempted, bool) or not isinstance(death_observed, bool):
            raise ValueError("execution and death evidence must be booleans.")
        if not policy_action_attempted:
            self._save_motivation_if_dirty(connection)
            return {
                "world_model_updated": False, "prediction_error": None,
                "prediction_used": False,
                "motivation_learning_progress": self.motivation.state_dict()["learning_progress"],
            }

        selected_prediction = prediction if prediction is not None else self.predict(previous, action_name)
        prediction_error = None
        if selected_prediction is not None:
            predicted = {
                "reward": selected_prediction.get("expected_reward"),
                "health_delta": selected_prediction.get("expected_health_delta"),
                "hunger_delta": selected_prediction.get("expected_hunger_delta"),
                "movement_distance": selected_prediction.get("expected_movement_distance"),
            }
            old_health, new_health = _finite(previous.get("health")), _finite(current.get("health"))
            old_hunger, new_hunger = _finite(previous.get("hunger")), _finite(current.get("hunger"))
            actual = {
                "reward": reward,
                "health_delta": new_health - old_health
                if old_health is not None and new_health is not None else None,
                "hunger_delta": new_hunger - old_hunger
                if old_hunger is not None and new_hunger is not None else None,
                "movement_distance": _movement_distance(previous, current),
            }
            prediction_error = self.motivation.observe_prediction(predicted, actual)

        updated = self.world_model.observe_transition(
            previous, action_name, current, reward=reward,
            death_observed=death_observed, policy_action_attempted=True,
        )
        if updated:
            self._world_model_dirty = True
            self._world_model_transitions_since_save += 1
            if (
                self.world_model_revision is None
                or self._world_model_transitions_since_save
                >= WORLD_MODEL_PERSIST_EVERY_TRANSITIONS
                or death_observed
            ):
                self._save_world_model_if_dirty(connection)
        if prediction_error is not None:
            self._motivation_dirty = True
        # A completed transition is a natural durability boundary. Observations
        # between transitions are batched, but their latest state is flushed here.
        self._save_motivation_if_dirty(connection)
        return {
            "world_model_updated": updated,
            "prediction_error": prediction_error,
            "prediction_used": selected_prediction is not None,
            "motivation_learning_progress": self.motivation.state_dict()["learning_progress"],
        }
