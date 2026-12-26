"""Bounded internal-need, novelty, and learning-progress signals.

These values describe the agent's internal state. They do not issue actions, add
reward automatically, override the policy, or impose rules such as fleeing from
specific entities. A later experiment can expose selected signals to the learner
and test whether they improve behavior.
"""
from __future__ import annotations

from collections import OrderedDict
import math
from typing import Any

from brain.world_model import context_key_for_observation

MOTIVATION_STATE_VERSION = 1
PREDICTION_METRICS = ("reward", "health_delta", "hunger_delta", "movement_distance")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _unit_need(value: Any, maximum: float) -> float | None:
    number = _finite(value)
    if number is None:
        return None
    return max(0.0, min(1.0, (maximum - number) / maximum))


class IntrinsicMotivationState:
    """Track homeostatic needs, context novelty, and recent prediction progress."""

    def __init__(
        self,
        *,
        maximum_contexts: int = 2048,
        fast_error_alpha: float = 0.5,
        slow_error_alpha: float = 0.1,
    ) -> None:
        if (
            isinstance(maximum_contexts, bool)
            or not isinstance(maximum_contexts, int)
            or not 1 <= maximum_contexts <= 100000
        ):
            raise ValueError("maximum_contexts must be an integer from 1 to 100000.")
        for name, value in (
            ("fast_error_alpha", fast_error_alpha),
            ("slow_error_alpha", slow_error_alpha),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0.0 < float(value) <= 1.0:
                raise ValueError(f"{name} must be finite and in (0, 1].")
        if slow_error_alpha > fast_error_alpha:
            raise ValueError("slow_error_alpha must not exceed fast_error_alpha.")

        self.maximum_contexts = maximum_contexts
        self.fast_error_alpha = float(fast_error_alpha)
        self.slow_error_alpha = float(slow_error_alpha)
        self._context_counts: OrderedDict[str, int] = OrderedDict()
        self._prediction_error_samples = 0
        self._fast_error: float | None = None
        self._slow_error: float | None = None
        self._last_error: float | None = None
        self._learning_progress = 0.0

    def observe(self, observation: dict[str, Any]) -> dict[str, float | None]:
        """Update bounded novelty counts and return non-actioning need signals."""
        if not isinstance(observation, dict):
            raise ValueError("observation must be an object.")
        key = context_key_for_observation(observation)
        previous_count = self._context_counts.get(key, 0)
        novelty = 1.0 / math.sqrt(previous_count + 1.0)
        if key in self._context_counts:
            self._context_counts.move_to_end(key)
        self._context_counts[key] = min(previous_count + 1, 1_000_000_000)
        while len(self._context_counts) > self.maximum_contexts:
            self._context_counts.popitem(last=False)

        return {
            "health_need": _unit_need(observation.get("health"), 20.0),
            "hunger_need": _unit_need(observation.get("hunger"), 20.0),
            "context_novelty": round(novelty, 5),
            "learning_progress": round(self._learning_progress, 5),
            "prediction_error": (
                round(self._last_error, 5) if self._last_error is not None else None
            ),
        }

    def observe_prediction(
        self,
        predicted: dict[str, Any],
        actual: dict[str, Any],
    ) -> float | None:
        """Update learning-progress estimate from a completed prediction.

        The current prediction error is the mean absolute error over metrics
        available on both sides. Learning progress is positive when the fast
        error estimate improves relative to the slower baseline.
        """
        if not isinstance(predicted, dict) or not isinstance(actual, dict):
            raise ValueError("predicted and actual outcomes must be objects.")
        errors = []
        for metric in PREDICTION_METRICS:
            predicted_value = _finite(predicted.get(metric))
            actual_value = _finite(actual.get(metric))
            if predicted_value is not None and actual_value is not None:
                errors.append(abs(predicted_value - actual_value))
        if not errors:
            return None

        error = sum(errors) / len(errors)
        self._prediction_error_samples += 1
        if self._fast_error is None or self._slow_error is None:
            self._fast_error = error
            self._slow_error = error
        else:
            self._fast_error = (
                self.fast_error_alpha * error
                + (1.0 - self.fast_error_alpha) * self._fast_error
            )
            self._slow_error = (
                self.slow_error_alpha * error
                + (1.0 - self.slow_error_alpha) * self._slow_error
            )
        self._last_error = error
        denominator = max(0.25, self._slow_error)
        self._learning_progress = max(
            0.0,
            min(1.0, (self._slow_error - self._fast_error) / denominator),
        )
        return error

    def state_dict(self) -> dict[str, Any]:
        return {
            "version": MOTIVATION_STATE_VERSION,
            "config": {
                "maximum_contexts": self.maximum_contexts,
                "fast_error_alpha": self.fast_error_alpha,
                "slow_error_alpha": self.slow_error_alpha,
            },
            "context_counts": list(self._context_counts.items()),
            "prediction_error_samples": self._prediction_error_samples,
            "fast_error": self._fast_error,
            "slow_error": self._slow_error,
            "last_error": self._last_error,
            "learning_progress": self._learning_progress,
        }

    @classmethod
    def from_state_dict(cls, state: Any) -> "IntrinsicMotivationState":
        if not isinstance(state, dict) or state.get("version") != MOTIVATION_STATE_VERSION:
            raise ValueError("unsupported motivation-state version.")
        config = state.get("config")
        if not isinstance(config, dict):
            raise ValueError("motivation-state config must be an object.")
        model = cls(**config)
        context_counts = state.get("context_counts")
        if not isinstance(context_counts, list):
            raise ValueError("context_counts must be a list.")
        for item in context_counts:
            if (
                not isinstance(item, (list, tuple)) or len(item) != 2
                or not isinstance(item[0], str) or not item[0]
                or isinstance(item[1], bool) or not isinstance(item[1], int)
                or item[1] < 0
            ):
                raise ValueError("invalid context-count entry.")
            if item[0] in model._context_counts:
                raise ValueError("duplicate context-count entry.")
            model._context_counts[item[0]] = item[1]
        if len(model._context_counts) > model.maximum_contexts:
            raise ValueError("context-count state exceeds configured maximum.")
        samples = state.get("prediction_error_samples")
        if isinstance(samples, bool) or not isinstance(samples, int) or samples < 0:
            raise ValueError("prediction_error_samples must be non-negative.")
        model._prediction_error_samples = samples
        values = {
            name: _finite(state.get(name))
            for name in ("fast_error", "slow_error", "last_error")
        }
        if samples == 0 and any(value is not None for value in values.values()):
            raise ValueError("prediction errors cannot exist without samples.")
        if samples > 0 and any(value is None or value < 0 for value in values.values()):
            raise ValueError("prediction error state is incomplete or invalid.")
        model._fast_error = values["fast_error"]
        model._slow_error = values["slow_error"]
        model._last_error = values["last_error"]
        progress = _finite(state.get("learning_progress"))
        if progress is None or not 0.0 <= progress <= 1.0:
            raise ValueError("learning_progress must be between 0 and 1.")
        model._learning_progress = progress
        return model
