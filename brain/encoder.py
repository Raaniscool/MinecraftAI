"""Convert bounded Mineflayer observations into a fixed neural input vector."""
from __future__ import annotations

import math
from typing import Any

OBSERVATION_SIZE = 12


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    return value if math.isfinite(value) else default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def encode_observation(observation: dict[str, Any]) -> list[float]:
    """Encode only information already present in the local sensor payload.

    Feature order:
      0 health fraction, 1 hunger fraction,
      2 yaw sine, 3 yaw cosine, 4 normalized pitch,
      5-7 normalized velocity x/y/z,
      8 on-ground flag, 9 nearby-entity count,
      10 nearest-entity distance, 11 block-below-present flag.
    """
    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object.")

    health = _clamp(_number(observation.get("health"), 0.0) / 20.0, 0.0, 1.0)
    hunger = _clamp(_number(observation.get("hunger"), 0.0) / 20.0, 0.0, 1.0)

    orientation = observation.get("orientation")
    if not isinstance(orientation, dict):
        orientation = {}
    yaw = _number(orientation.get("yaw"), 0.0)
    pitch = _number(orientation.get("pitch"), 0.0)
    pitch_normalized = _clamp(pitch / (math.pi / 2.0), -1.0, 1.0)

    velocity = observation.get("velocity")
    if not isinstance(velocity, dict):
        velocity = {}
    velocity_x = _clamp(_number(velocity.get("x"), 0.0) / 0.5, -1.0, 1.0)
    velocity_y = _clamp(_number(velocity.get("y"), 0.0) / 0.5, -1.0, 1.0)
    velocity_z = _clamp(_number(velocity.get("z"), 0.0) / 0.5, -1.0, 1.0)

    nearby = observation.get("nearby_entities")
    if not isinstance(nearby, list):
        nearby = []
    nearby_count = _clamp(len(nearby) / 5.0, 0.0, 1.0)

    distances = []
    for entity in nearby:
        if isinstance(entity, dict):
            distance = _number(entity.get("distance"), 8.0)
            distances.append(_clamp(distance / 8.0, 0.0, 1.0))
    nearest_distance = min(distances) if distances else 1.0

    environment = observation.get("environment")
    if not isinstance(environment, dict):
        environment = {}

    return [
        health,
        hunger,
        math.sin(yaw),
        math.cos(yaw),
        pitch_normalized,
        velocity_x,
        velocity_y,
        velocity_z,
        1.0 if observation.get("on_ground") is True else 0.0,
        nearby_count,
        nearest_distance,
        1.0 if environment.get("block_below") else 0.0,
    ]
