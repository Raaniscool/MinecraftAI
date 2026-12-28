"""Fixed-schema cognitive features for an optional learned-policy input tail.

This module only encodes observations, motivation diagnostics, and empirical
outcome predictions. It does not select actions, add rewards, or override policy
decisions. Integration into PPO requires an explicit observation-schema and
checkpoint migration; this module does not change the current encoder dimensions.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any

from brain.actions import ACTION_NAMES
from brain.world_model import TransitionOutcomeModel

COGNITIVE_FEATURE_SCHEMA_VERSION = 2

# Use the complete action vocabulary, including attack_entity. Combat outcomes
# are part of survival experience and must not be hidden from a future policy.
COGNITIVE_ACTION_NAMES = ACTION_NAMES

MOTIVATION_FEATURE_NAMES = (
    "health_need",
    "health_need_known",
    "hunger_need",
    "hunger_need_known",
    "context_novelty",
    "learning_progress",
    "prediction_error_scaled",
    "prediction_error_known",
)

ACTION_OUTCOME_FEATURE_NAMES = (
    "evidence",
    "support_confidence",
    "expected_reward",
    "reward_uncertainty",
    "expected_health_delta",
    "health_delta_known",
    "expected_hunger_delta",
    "hunger_delta_known",
    "death_probability",
    "expected_movement_distance",
    "movement_distance_known",
)

COGNITIVE_FEATURE_NAMES = (
    MOTIVATION_FEATURE_NAMES
    + tuple(
        f"{action_name}.{feature_name}"
        for action_name in COGNITIVE_ACTION_NAMES
        for feature_name in ACTION_OUTCOME_FEATURE_NAMES
    )
)
COGNITIVE_FEATURE_COUNT = len(COGNITIVE_FEATURE_NAMES)
COGNITIVE_FEATURE_SCHEMA_SHA256 = hashlib.sha256(
    (
        f"cognitive-feature-schema-v{COGNITIVE_FEATURE_SCHEMA_VERSION}\n"
        + "\n".join(COGNITIVE_FEATURE_NAMES)
    ).encode("utf-8")
).hexdigest()


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _unit(value: Any, *, default: float = 0.0) -> float:
    number = _finite(value)
    if number is None:
        return default
    return max(0.0, min(1.0, number))


def _signed(value: Any, scale: float) -> tuple[float, float]:
    number = _finite(value)
    if number is None:
        return 0.5, 0.0
    return (math.tanh(number / scale) + 1.0) * 0.5, 1.0


def append_cognitive_features(
    base_features: list[float] | tuple[float, ...],
    cognitive_features: list[float] | tuple[float, ...],
    *,
    expected_base_size: int,
    schema_version: int = COGNITIVE_FEATURE_SCHEMA_VERSION,
    schema_sha256: str = COGNITIVE_FEATURE_SCHEMA_SHA256,
) -> tuple[float, ...]:
    """Append the cognitive tail only when both widths and schema identity match.

    This helper deliberately requires the caller to state the expected base
    width and the schema identity it was built against. It prevents an old or
    differently ordered feature vector from being silently fed to a checkpoint.
    """
    if isinstance(expected_base_size, bool) or not isinstance(expected_base_size, int) or expected_base_size < 1:
        raise ValueError("expected_base_size must be a positive integer.")
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version != COGNITIVE_FEATURE_SCHEMA_VERSION
    ):
        raise ValueError("cognitive feature schema version mismatch.")
    if schema_sha256 != COGNITIVE_FEATURE_SCHEMA_SHA256:
        raise ValueError("cognitive feature schema fingerprint mismatch.")
    if not isinstance(base_features, (list, tuple)) or len(base_features) != expected_base_size:
        raise ValueError("base feature width does not match expected_base_size.")
    if not isinstance(cognitive_features, (list, tuple)) or len(cognitive_features) != COGNITIVE_FEATURE_COUNT:
        raise ValueError("cognitive feature width does not match the current schema.")

    base_values: list[float] = []
    for value in base_features:
        number = _finite(value)
        if number is None:
            raise ValueError("base features must contain only finite numeric values.")
        base_values.append(number)

    cognitive_values: list[float] = []
    for value in cognitive_features:
        number = _finite(value)
        if number is None or not 0.0 <= number <= 1.0:
            raise ValueError("cognitive features must be finite normalized values.")
        cognitive_values.append(number)

    return tuple(base_values + cognitive_values)


def expand_first_layer_weight(
    weight: Any,
    *,
    expected_input_size: int,
    appended_feature_count: int = COGNITIVE_FEATURE_COUNT,
) -> Any:
    """Return a zero-tail-expanded 2-D tensor without modifying the source.

    This helper is intended for an explicit checkpoint migration. It preserves
    every existing input column, uses the source tensor's dtype/device, and
    initializes only the appended feature columns to zero. The caller must
    separately update observation/checkpoint schema metadata and test a
    disposable checkpoint copy.
    """
    if (
        isinstance(expected_input_size, bool)
        or not isinstance(expected_input_size, int)
        or expected_input_size < 1
    ):
        raise ValueError("expected_input_size must be a positive integer.")
    if (
        isinstance(appended_feature_count, bool)
        or not isinstance(appended_feature_count, int)
        or appended_feature_count != COGNITIVE_FEATURE_COUNT
    ):
        raise ValueError(
            "appended_feature_count must match the current cognitive feature schema."
        )

    shape = getattr(weight, "shape", None)
    if (
        shape is None
        or len(shape) != 2
        or int(shape[0]) < 1
        or int(shape[1]) != expected_input_size
        or not callable(getattr(weight, "new_zeros", None))
    ):
        raise ValueError("weight must be a 2-D tensor with the expected input width.")

    expanded = weight.new_zeros(
        (int(shape[0]), expected_input_size + appended_feature_count)
    )
    expanded[:, :expected_input_size].copy_(weight)
    return expanded


def encode_cognitive_features(
    observation: dict[str, Any],
    motivation_signals: dict[str, Any] | None,
    world_model: TransitionOutcomeModel | None,
) -> tuple[float, ...]:
    """Return a finite, normalized vector in the fixed schema order.

    Missing sensors are represented by value/mask pairs. The world model is
    queried for each fixed action in COGNITIVE_ACTION_NAMES order. No model state
    is mutated and no selected action is changed.
    """
    if not isinstance(observation, dict):
        raise ValueError("observation must be an object.")
    if motivation_signals is None:
        motivation_signals = {}
    if not isinstance(motivation_signals, dict):
        raise ValueError("motivation_signals must be an object or None.")
    if world_model is not None and not callable(getattr(world_model, "predict", None)):
        raise ValueError("world_model must expose a callable predict method.")

    features: list[float] = []

    health_need = _finite(motivation_signals.get("health_need"))
    hunger_need = _finite(motivation_signals.get("hunger_need"))
    features.extend((
        _unit(health_need),
        float(health_need is not None),
        _unit(hunger_need),
        float(hunger_need is not None),
        _unit(motivation_signals.get("context_novelty")),
        _unit(motivation_signals.get("learning_progress")),
    ))

    prediction_error = _finite(motivation_signals.get("prediction_error"))
    if prediction_error is None or prediction_error < 0:
        features.extend((0.0, 0.0))
    else:
        features.extend((
            1.0 - math.exp(-prediction_error / 4.0),
            1.0,
        ))

    for action_name in COGNITIVE_ACTION_NAMES:
        prediction = (
            world_model.predict(observation, action_name)
            if world_model is not None else None
        )
        if prediction is None:
            features.extend((0.0,) * len(ACTION_OUTCOME_FEATURE_NAMES))
            continue
        if not isinstance(prediction, dict):
            raise ValueError("world_model predictions must be objects or None.")

        expected_reward, _ = _signed(prediction.get("expected_reward"), 3.0)
        reward_stddev = _finite(prediction.get("reward_stddev"))
        health_delta, health_known = _signed(
            prediction.get("expected_health_delta"), 4.0
        )
        hunger_delta, hunger_known = _signed(
            prediction.get("expected_hunger_delta"), 4.0
        )
        movement = _finite(prediction.get("expected_movement_distance"))
        if movement is None or movement < 0:
            movement_value, movement_known = 0.0, 0.0
        else:
            movement_value = math.tanh(movement / 16.0)
            movement_known = 1.0

        features.extend((
            1.0,
            _unit(prediction.get("support_confidence")),
            expected_reward,
            math.tanh(max(0.0, reward_stddev or 0.0) / 3.0),
            health_delta,
            health_known,
            hunger_delta,
            hunger_known,
            _unit(prediction.get("death_probability")),
            movement_value,
            movement_known,
        ))

    if len(features) != COGNITIVE_FEATURE_COUNT:
        raise RuntimeError(
            f"cognitive feature schema mismatch: {len(features)} != {COGNITIVE_FEATURE_COUNT}"
        )
    if any(not math.isfinite(value) or not 0.0 <= value <= 1.0 for value in features):
        raise RuntimeError("cognitive feature encoder produced an invalid value.")
    return tuple(float(value) for value in features)
