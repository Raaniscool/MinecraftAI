"""A small empirical one-step outcome model for MINEBRAIN.

This is a predictive baseline, not a causal world model. It forecasts observed
outcomes conditioned on the selected action and preceding context. It never
selects an action and must not be interpreted as the effect of intervening on an
action because experience is observational and may be confounded.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any

WORLD_MODEL_VERSION = 1
METRICS = ("reward", "health_delta", "hunger_delta", "movement_distance")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _label(value: Any) -> str | None:
    return value.strip()[:96] if isinstance(value, str) and value.strip() else None


def _context_observation_parts(
    observation: dict[str, Any],
) -> tuple[float | None, float | None, str | None, str | None, list[dict[str, Any]]]:
    if not isinstance(observation, dict):
        raise ValueError("observation must be an object.")
    health = _finite(observation.get("health"))
    hunger = _finite(observation.get("hunger"))
    environment = observation.get("environment")
    if not isinstance(environment, dict):
        environment = {}
    dimension = _label(observation.get("dimension")) or _label(environment.get("dimension"))
    biome = _label(observation.get("biome")) or _label(environment.get("biome"))
    nearby = observation.get("nearby_entities")
    entities = [entity for entity in nearby if isinstance(entity, dict)] if isinstance(nearby, list) else []
    return health, hunger, dimension, biome, entities


def _context_base_payload(
    health: float | None,
    hunger: float | None,
    dimension: str | None,
    biome: str | None,
) -> dict[str, Any]:
    return {
        "dimension": dimension,
        "biome": biome,
        "health_band": max(0, min(4, int(health // 5))) if health is not None else None,
        "hunger_band": max(0, min(4, int(hunger // 5))) if hunger is not None else None,
    }


def legacy_context_key_for_observation(observation: dict[str, Any]) -> str:
    """Return the pre-stable-identity key so old snapshots remain queryable."""
    health, hunger, dimension, biome, entities = _context_observation_parts(observation)
    entity_ids: set[int] = set()
    for entity in entities:
        value = entity.get("entity_type_id")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            entity_ids.add(value)
    payload = {
        **_context_base_payload(health, hunger, dimension, biome),
        "entity_type_ids": sorted(entity_ids)[:8],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def context_key_for_observation(observation: dict[str, Any]) -> str:
    """Build a coarse context key using stable entity names when available."""
    health, hunger, dimension, biome, entities = _context_observation_parts(observation)
    entity_keys: set[str] = set()
    for entity in entities:
        name = _label(entity.get("name"))
        if not name or name.casefold() == "unknown":
            name = _label(entity.get("entity_name"))
        # The body uses the literal placeholder "unknown" when no entity name
        # exists. Do not collapse unrelated numeric entity types into one
        # shared unknown-name context; fall back to the registry ID instead.
        if name and name.casefold() != "unknown":
            entity_keys.add("name:" + name.casefold())
            continue
        value = entity.get("entity_type_id")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            entity_keys.add("registry_id:" + str(value))
    payload = {
        **_context_base_payload(health, hunger, dimension, biome),
        "entity_keys": sorted(entity_keys)[:8],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


@dataclass(slots=True)
class RunningMoments:
    count: int = 0
    mean: float = 0.0
    m2: float = 0.0

    def update(self, value: float) -> None:
        if not math.isfinite(value):
            raise ValueError("sample must be finite.")
        self.count += 1
        delta = value - self.mean
        self.mean += delta / self.count
        self.m2 += delta * (value - self.mean)

    @property
    def variance(self) -> float:
        return max(0.0, self.m2 / self.count) if self.count else 0.0

    @property
    def standard_deviation(self) -> float:
        return math.sqrt(self.variance)

    def to_dict(self) -> dict[str, float | int]:
        return {"count": self.count, "mean": self.mean, "m2": self.m2}

    @classmethod
    def from_dict(cls, value: Any) -> "RunningMoments":
        if not isinstance(value, dict):
            raise ValueError("running-moments state must be an object.")
        count = value.get("count")
        mean = value.get("mean")
        m2 = value.get("m2")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("running-moments count must be a non-negative integer.")
        if _finite(mean) is None or _finite(m2) is None or float(m2) < -1e-9:
            raise ValueError("running-moments values must be finite and m2 non-negative.")
        mean_value = float(mean)
        m2_value = max(0.0, float(m2))
        # Welford accumulators have exact zero mean/M2 before the first sample,
        # and zero M2 after exactly one sample. Reject impossible persisted
        # states instead of allowing corrupted statistics to affect forecasts.
        if count == 0 and (abs(mean_value) > 1e-9 or m2_value > 1e-9):
            raise ValueError("empty running-moments state must have zero mean and m2.")
        if count == 1 and m2_value > 1e-9:
            raise ValueError("single-sample running-moments state must have zero m2.")
        return cls(count=count, mean=mean_value, m2=m2_value)


@dataclass(slots=True)
class OutcomeBucket:
    count: int = 0
    death_count: int = 0
    reward: RunningMoments | None = None
    health_delta: RunningMoments | None = None
    hunger_delta: RunningMoments | None = None
    movement_distance: RunningMoments | None = None

    def __post_init__(self) -> None:
        for name in METRICS:
            if getattr(self, name) is None:
                setattr(self, name, RunningMoments())

    def update(
        self,
        *,
        reward: float,
        health_delta: float | None,
        hunger_delta: float | None,
        movement_distance: float | None,
        death_observed: bool,
    ) -> None:
        self.count += 1
        self.death_count += int(death_observed)
        self.reward.update(reward)
        if health_delta is not None:
            self.health_delta.update(health_delta)
        if hunger_delta is not None:
            self.hunger_delta.update(hunger_delta)
        if movement_distance is not None:
            self.movement_distance.update(movement_distance)

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "death_count": self.death_count,
            **{name: getattr(self, name).to_dict() for name in METRICS},
        }

    @classmethod
    def from_dict(cls, value: Any) -> "OutcomeBucket":
        if not isinstance(value, dict):
            raise ValueError("outcome bucket must be an object.")
        count = value.get("count")
        deaths = value.get("death_count")
        if (
            isinstance(count, bool) or not isinstance(count, int) or count < 0
            or isinstance(deaths, bool) or not isinstance(deaths, int)
            or not 0 <= deaths <= count
        ):
            raise ValueError("outcome bucket counts are invalid.")
        bucket = cls(count=count, death_count=deaths)
        for name in METRICS:
            setattr(bucket, name, RunningMoments.from_dict(value.get(name)))
        if bucket.reward.count != count:
            raise ValueError("reward sample count must match bucket count.")
        if bucket.health_delta.count > count or bucket.hunger_delta.count > count:
            raise ValueError("state-delta sample counts cannot exceed bucket count.")
        if bucket.movement_distance.count > count:
            raise ValueError("movement sample count cannot exceed bucket count.")
        return bucket


class TransitionOutcomeModel:
    """Online empirical predictor with context/action/global backoff.

    A prediction is returned only when its backing bucket has enough support.
    All outputs describe observed conditional associations, not causal effects.
    """

    def __init__(
        self,
        *,
        minimum_context_samples: int = 4,
        minimum_action_samples: int = 8,
        minimum_global_samples: int = 12,
        maximum_contexts: int = 2048,
    ) -> None:
        for name, value, maximum in (
            ("minimum_context_samples", minimum_context_samples, 100000),
            ("minimum_action_samples", minimum_action_samples, 100000),
            ("minimum_global_samples", minimum_global_samples, 100000),
            ("maximum_contexts", maximum_contexts, 100000),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be an integer from 1 to {maximum}.")
        self.minimum_context_samples = minimum_context_samples
        self.minimum_action_samples = minimum_action_samples
        self.minimum_global_samples = minimum_global_samples
        self.maximum_contexts = maximum_contexts
        self._global = OutcomeBucket()
        self._by_action: dict[str, OutcomeBucket] = {}
        self._by_context: OrderedDict[tuple[str, str], OutcomeBucket] = OrderedDict()

    @staticmethod
    def _position(observation: dict[str, Any]) -> tuple[float, float] | None:
        position = observation.get("position")
        if not isinstance(position, dict):
            return None
        x = _finite(position.get("x"))
        z = _finite(position.get("z"))
        return (x, z) if x is not None and z is not None else None

    def observe_transition(
        self,
        previous: dict[str, Any],
        action_name: str,
        current: dict[str, Any],
        *,
        reward: float,
        death_observed: bool = False,
        policy_action_attempted: bool = False,
    ) -> bool:
        """Update statistics from a completed, observed transition.

        Actions that were never attempted are excluded. Failed-but-attempted
        actions remain useful observed outcomes. Death must be passed as an
        explicit observed event; a generic terminal flag is not assumed to mean
        death.
        """
        if not isinstance(previous, dict) or not isinstance(current, dict):
            raise ValueError("previous and current observations must be objects.")
        if not isinstance(action_name, str) or not action_name.strip() or len(action_name) > 96:
            raise ValueError("action_name must be a non-empty string up to 96 characters.")
        reward_value = _finite(reward)
        if reward_value is None:
            raise ValueError("reward must be finite.")
        if not isinstance(death_observed, bool) or not isinstance(policy_action_attempted, bool):
            raise ValueError("death_observed and policy_action_attempted must be booleans.")
        if not policy_action_attempted:
            return False

        old_health = _finite(previous.get("health"))
        new_health = _finite(current.get("health"))
        old_hunger = _finite(previous.get("hunger"))
        new_hunger = _finite(current.get("hunger"))
        health_delta = (
            new_health - old_health
            if old_health is not None and new_health is not None else None
        )
        hunger_delta = (
            new_hunger - old_hunger
            if old_hunger is not None and new_hunger is not None else None
        )
        old_position = self._position(previous)
        new_position = self._position(current)
        movement = None
        if old_position is not None and new_position is not None:
            movement = math.hypot(
                new_position[0] - old_position[0],
                new_position[1] - old_position[1],
            )

        context_key = context_key_for_observation(previous)
        sample = {
            "reward": reward_value,
            "health_delta": health_delta,
            "hunger_delta": hunger_delta,
            "movement_distance": movement,
            "death_observed": death_observed,
        }
        self._global.update(**sample)
        self._by_action.setdefault(action_name, OutcomeBucket()).update(**sample)
        key = (action_name, context_key)
        bucket = self._by_context.get(key)
        if bucket is None:
            bucket = OutcomeBucket()
            self._by_context[key] = bucket
        else:
            self._by_context.move_to_end(key)
        bucket.update(**sample)
        while len(self._by_context) > self.maximum_contexts:
            self._by_context.popitem(last=False)
        return True

    @staticmethod
    def _prediction(bucket: OutcomeBucket, source: str, context_key: str) -> dict[str, Any]:
        return {
            "source_level": source,
            "context_key": context_key,
            "support": bucket.count,
            "support_confidence": round(bucket.count / (bucket.count + 8.0), 5),
            "expected_reward": round(bucket.reward.mean, 5),
            "reward_stddev": round(bucket.reward.standard_deviation, 5),
            "expected_health_delta": (
                round(bucket.health_delta.mean, 5) if bucket.health_delta.count else None
            ),
            "expected_hunger_delta": (
                round(bucket.hunger_delta.mean, 5) if bucket.hunger_delta.count else None
            ),
            "expected_movement_distance": (
                round(bucket.movement_distance.mean, 5)
                if bucket.movement_distance.count else None
            ),
            "death_probability": round(
                (bucket.death_count + 0.5) / (bucket.count + 1.0), 5
            ),
            "causal_claim_allowed": False,
            "evidence_basis": "observational_action_context_outcome_statistics",
        }

    def predict(
        self, observation: dict[str, Any], action_name: str
    ) -> dict[str, Any] | None:
        """Forecast a candidate action's observed outcomes; does not choose it."""
        if not isinstance(action_name, str) or not action_name.strip() or len(action_name) > 96:
            raise ValueError("action_name must be a non-empty string up to 96 characters.")
        context_key = context_key_for_observation(observation)
        # Prefer a sufficiently supported stable-name context, but do not let a
        # sparse new bucket shadow a better-supported legacy numeric-ID bucket.
        context_keys = [context_key]
        legacy_key = legacy_context_key_for_observation(observation)
        if legacy_key != context_key:
            context_keys.append(legacy_key)
        for candidate_key in context_keys:
            bucket = self._by_context.get((action_name, candidate_key))
            if bucket is not None and bucket.count >= self.minimum_context_samples:
                return self._prediction(bucket, "action_context", context_key)
        bucket = self._by_action.get(action_name)
        if bucket is not None and bucket.count >= self.minimum_action_samples:
            return self._prediction(bucket, "action", context_key)
        if self._global.count >= self.minimum_global_samples:
            return self._prediction(self._global, "global", context_key)
        return None

    def state_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable state snapshot."""
        return {
            "version": WORLD_MODEL_VERSION,
            "config": {
                "minimum_context_samples": self.minimum_context_samples,
                "minimum_action_samples": self.minimum_action_samples,
                "minimum_global_samples": self.minimum_global_samples,
                "maximum_contexts": self.maximum_contexts,
            },
            "global": self._global.to_dict(),
            "by_action": {
                key: value.to_dict() for key, value in sorted(self._by_action.items())
            },
            "by_context": [
                {
                    "action_name": action,
                    "context_key": context,
                    "bucket": bucket.to_dict(),
                }
                for (action, context), bucket in self._by_context.items()
            ],
        }

    @classmethod
    def from_state_dict(cls, state: Any) -> "TransitionOutcomeModel":
        if not isinstance(state, dict) or state.get("version") != WORLD_MODEL_VERSION:
            raise ValueError("unsupported world-model state version.")
        config = state.get("config")
        if not isinstance(config, dict):
            raise ValueError("world-model config must be an object.")
        model = cls(**config)
        model._global = OutcomeBucket.from_dict(state.get("global"))
        by_action = state.get("by_action")
        by_context = state.get("by_context")
        if not isinstance(by_action, dict) or not isinstance(by_context, list):
            raise ValueError("world-model statistics must be objects/lists.")
        model._by_action = {}
        for key, value in by_action.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("invalid action key in world-model state.")
            model._by_action[key] = OutcomeBucket.from_dict(value)
        model._by_context = OrderedDict()
        for item in by_context:
            if not isinstance(item, dict):
                raise ValueError("invalid context entry in world-model state.")
            action = item.get("action_name")
            context = item.get("context_key")
            if not isinstance(action, str) or not action.strip() or not isinstance(context, str) or not context:
                raise ValueError("invalid action/context key in world-model state.")
            key = (action, context)
            if key in model._by_context:
                raise ValueError("duplicate context entry in world-model state.")
            model._by_context[key] = OutcomeBucket.from_dict(item.get("bucket"))
        if len(model._by_context) > model.maximum_contexts:
            raise ValueError("world-model state exceeds maximum_contexts.")
        for name, bucket in model._by_action.items():
            if bucket.count > model._global.count:
                raise ValueError(f"action bucket {name!r} exceeds global sample count.")
        if any(bucket.count > model._global.count for bucket in model._by_context.values()):
            raise ValueError("context bucket exceeds global sample count.")
        return model
