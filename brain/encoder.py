"""Encode body, inventory, nearby interactables, and open-window state."""
from __future__ import annotations

import math
from typing import Any

BASE_OBSERVATION_SIZE = 12
NEARBY_ENTITY_COUNT = 8
ENTITY_FEATURES_PER_TARGET = 6
CURIOSITY_FEATURE_COUNT = 5
MEMORY_SUMMARY_FEATURE_COUNT = 10
MEMORY_ENTITY_TARGET_COUNT = 8
MEMORY_ENTITY_FEATURES_PER_TARGET = 4
MEMORY_FEATURE_COUNT = (
    MEMORY_SUMMARY_FEATURE_COUNT
    + MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET
)
MEMORY_FEATURE_NAMES = (
    "max_salience",
    "max_harm_probability",
    "mean_harm_probability",
    "max_confidence",
    "unknown_entity_fraction",
    "mean_damage_ratio",
    "recent_harm_rate",
    "working_memory_recurrence",
    "max_recalled_episode_salience",
    "mean_recalled_episode_frequency",
)
RESERVED_LEGACY_ENTITY_FEATURE_COUNT = 6
PLAYER_INVENTORY_SLOT_COUNT = 46
INTERACTABLE_COUNT = 8
WINDOW_SLOT_COUNT = 90
ITEM_FEATURES_PER_SLOT = 3
INTERACTABLE_FEATURES_PER_TARGET = 5
WINDOW_META_FEATURES = 5
RESOURCE_TARGET_COUNT = 8
RESOURCE_FEATURES_PER_TARGET = 7
RECIPE_TARGET_COUNT = 8
RECIPE_FEATURES_PER_TARGET = 6
QUESTION_TARGET_COUNT = 8
QUESTION_FEATURES_PER_TARGET = 5
PLACEMENT_TARGET_COUNT = 8
PLACEMENT_FEATURES_PER_TARGET = 8
LEGACY_CANDIDATE_FEATURE_COUNT = (
    RESOURCE_TARGET_COUNT * RESOURCE_FEATURES_PER_TARGET
    + RECIPE_TARGET_COUNT * RECIPE_FEATURES_PER_TARGET
    + QUESTION_TARGET_COUNT * QUESTION_FEATURES_PER_TARGET
)
PLACEMENT_CANDIDATE_FEATURE_COUNT = (
    PLACEMENT_TARGET_COUNT * PLACEMENT_FEATURES_PER_TARGET
)
CANDIDATE_FEATURE_COUNT = (
    LEGACY_CANDIDATE_FEATURE_COUNT + PLACEMENT_CANDIDATE_FEATURE_COUNT
)
NAVIGATION_DIRECTION_NAMES = ("forward", "left", "right", "back")
NAVIGATION_PATH_STATUS_NAMES = ("clear", "step_up", "blocked", "drop", "lava", "unknown")
VERTICAL_FEATURE_COUNT = 3
NAVIGATION_FEATURES_PER_DIRECTION = len(NAVIGATION_PATH_STATUS_NAMES) + 1
NAVIGATION_FEATURE_COUNT = (
    VERTICAL_FEATURE_COUNT
    + len(NAVIGATION_DIRECTION_NAMES) * NAVIGATION_FEATURES_PER_DIRECTION
)
FLUID_FEATURE_COUNT = 7
STATUS_EFFECT_TARGET_COUNT = 8
STATUS_EFFECT_FEATURES_PER_TARGET = 3
STATUS_EFFECT_FEATURE_COUNT = STATUS_EFFECT_TARGET_COUNT * STATUS_EFFECT_FEATURES_PER_TARGET
RECENT_DAMAGE_SOURCE_COUNT = 8
DAMAGE_SOURCE_FEATURES_PER_TARGET = 3
DAMAGE_SOURCE_FEATURE_COUNT = RECENT_DAMAGE_SOURCE_COUNT * DAMAGE_SOURCE_FEATURES_PER_TARGET
PERCEPTION_FEATURE_COUNT = (
    FLUID_FEATURE_COUNT + STATUS_EFFECT_FEATURE_COUNT + DAMAGE_SOURCE_FEATURE_COUNT
)

OBSERVATION_SIZE = (
    BASE_OBSERVATION_SIZE
    + NEARBY_ENTITY_COUNT * ENTITY_FEATURES_PER_TARGET
    + PLAYER_INVENTORY_SLOT_COUNT * ITEM_FEATURES_PER_SLOT
    + INTERACTABLE_COUNT * INTERACTABLE_FEATURES_PER_TARGET
    + WINDOW_SLOT_COUNT * ITEM_FEATURES_PER_SLOT
    + WINDOW_META_FEATURES
    + RESERVED_LEGACY_ENTITY_FEATURE_COUNT
    + CURIOSITY_FEATURE_COUNT
    + CANDIDATE_FEATURE_COUNT
    + NAVIGATION_FEATURE_COUNT
    + MEMORY_FEATURE_COUNT
    + PERCEPTION_FEATURE_COUNT
)
LEGACY_V12_OBSERVATION_SIZE = OBSERVATION_SIZE - PERCEPTION_FEATURE_COUNT
OBSERVATION_SCHEMA_VERSION = 10


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    return value if math.isfinite(value) else default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _item_features(item: Any) -> list[float]:
    if not isinstance(item, dict):
        return [0.0, 0.0, 0.0]
    item_type = _number(item.get("type"), 0.0)
    count = _number(item.get("count"), 0.0)
    max_durability = _number(item.get("max_durability"), 0.0)
    durability_used = _number(item.get("durability_used"), 0.0)
    durability_remaining = (
        _clamp((max_durability - durability_used) / max_durability, 0.0, 1.0)
        if max_durability > 0.0
        else 0.0
    )
    return [
        _clamp(item_type / 16384.0, 0.0, 1.0),
        _clamp(count / 64.0, 0.0, 1.0),
        durability_remaining,
    ]


def encode_observation(observation: dict[str, Any]) -> list[float]:
    """Encode a fixed-size numeric vector from the bounded body observation.

    The vector keeps slot and target positions stable. Registry type IDs are
    exposed as identifiers, not treated as a hand-written item-priority list.
    """
    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object.")

    health = _clamp(_number(observation.get("health"), 0.0) / 20.0, 0.0, 1.0)
    hunger = _clamp(_number(observation.get("hunger"), 0.0) / 20.0, 0.0, 1.0)

    orientation = observation.get("orientation")
    if not isinstance(orientation, dict):
        orientation = {}
    yaw = _number(orientation.get("yaw"), 0.0)

    position = observation.get("position")
    if not isinstance(position, dict):
        position = {}
    position_x = math.tanh(_number(position.get("x"), 0.0) / 128.0)
    position_z = math.tanh(_number(position.get("z"), 0.0) / 128.0)

    velocity = observation.get("velocity")
    if not isinstance(velocity, dict):
        velocity = {}
    velocity_x = _clamp(_number(velocity.get("x"), 0.0) / 0.5, -1.0, 1.0)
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

    features = [
        health,
        hunger,
        math.sin(yaw),
        math.cos(yaw),
        position_x,
        position_z,
        velocity_x,
        velocity_z,
        1.0 if observation.get("on_ground") is True else 0.0,
        nearby_count,
        nearest_distance,
        1.0 if environment.get("block_below") else 0.0,
    ]

    # Keep the nearest eight entities in fixed feature slots so the policy can
    # distinguish peaceful interactables without ever targeting player entities.
    for entity in nearby[:NEARBY_ENTITY_COUNT]:
        if not isinstance(entity, dict):
            features.extend([0.0] * ENTITY_FEATURES_PER_TARGET)
            continue
        entity_position = entity.get("position")
        if not isinstance(entity_position, dict):
            entity_position = {}
        delta_x = _number(entity_position.get("x")) - _number(position.get("x"))
        delta_y = _number(entity_position.get("y")) - _number(position.get("y"))
        delta_z = _number(entity_position.get("z")) - _number(position.get("z"))
        features.extend([
            _clamp(_number(entity.get("entity_type_id")) / 2048.0, 0.0, 1.0),
            _clamp(delta_x / 8.0, -1.0, 1.0),
            _clamp(delta_y / 8.0, -1.0, 1.0),
            _clamp(delta_z / 8.0, -1.0, 1.0),
            _clamp(_number(entity.get("distance"), 8.0) / 8.0, 0.0, 1.0),
            1.0 if entity.get("interactable") is True else 0.0,
        ])
    if len(nearby) < NEARBY_ENTITY_COUNT:
        features.extend(
            [0.0] * ((NEARBY_ENTITY_COUNT - len(nearby)) * ENTITY_FEATURES_PER_TARGET)
        )

    inventory = observation.get("inventory")
    if not isinstance(inventory, dict):
        inventory = {}
    inventory_slots = inventory.get("slots")
    if not isinstance(inventory_slots, list):
        inventory_slots = []
    slots_by_index = {}
    for entry in inventory_slots:
        if isinstance(entry, dict) and isinstance(entry.get("slot"), int):
            slots_by_index[entry["slot"]] = entry.get("item")
    for slot in range(PLAYER_INVENTORY_SLOT_COUNT):
        features.extend(_item_features(slots_by_index.get(slot)))

    interaction = observation.get("interaction")
    if not isinstance(interaction, dict):
        interaction = {}
    candidates = interaction.get("candidates")
    if not isinstance(candidates, list):
        candidates = []

    for index in range(INTERACTABLE_COUNT):
        candidate = candidates[index] if index < len(candidates) else None
        if not isinstance(candidate, dict):
            features.extend([0.0] * INTERACTABLE_FEATURES_PER_TARGET)
            continue
        block_type = _number(candidate.get("block_type"), 0.0)
        candidate_position = candidate.get("position")
        if not isinstance(candidate_position, dict):
            candidate_position = {}
        delta_x = _number(candidate_position.get("x")) - _number(position.get("x"))
        delta_y = _number(candidate_position.get("y")) - _number(position.get("y"))
        delta_z = _number(candidate_position.get("z")) - _number(position.get("z"))
        distance = _number(candidate.get("distance"), 0.0)
        features.extend([
            _clamp(block_type / 16384.0, 0.0, 1.0),
            _clamp(delta_x / 8.0, -1.0, 1.0),
            _clamp(delta_y / 8.0, -1.0, 1.0),
            _clamp(delta_z / 8.0, -1.0, 1.0),
            _clamp(distance / 8.0, 0.0, 1.0),
        ])

    window = interaction.get("window")
    if not isinstance(window, dict):
        window = {}
    window_slots = window.get("slots")
    if not isinstance(window_slots, list):
        window_slots = []
    window_by_index = {}
    for entry in window_slots:
        if isinstance(entry, dict) and isinstance(entry.get("slot"), int):
            window_by_index[entry["slot"]] = entry.get("item")
    for slot in range(WINDOW_SLOT_COUNT):
        features.extend(_item_features(window_by_index.get(slot)))

    cursor_item = window.get("cursor_item")
    cursor_features = _item_features(cursor_item)
    selected_hotbar_slot = _number(inventory.get("selected_hotbar_slot"), 0.0)
    features.extend([
        1.0 if window.get("is_open") is True else 0.0,
        _clamp(_number(window.get("slot_count"), 0.0) / WINDOW_SLOT_COUNT, 0.0, 1.0),
        cursor_features[0],
        cursor_features[1],
        _clamp(selected_hotbar_slot / 8.0, 0.0, 1.0),
    ])

    # These six v8 compatibility slots previously encoded a hand-labelled
    # nearest-hostile summary. Generic nearby entities are already represented
    # in the eight entity slots above, so keep the retired slots zero-filled.
    # This also neutralizes the old checkpoint weights without changing shape.
    features.extend([0.0] * RESERVED_LEGACY_ENTITY_FEATURE_COUNT)

    curiosity = observation.get("curiosity")
    if not isinstance(curiosity, dict):
        curiosity = {}
    new_blocks = curiosity.get("new_block_types")
    new_entities = curiosity.get("new_entity_types")
    new_items = curiosity.get("new_item_types")
    features.extend([
        _clamp(_number(curiosity.get("novelty_score")) / 10.0, 0.0, 1.0),
        _clamp(_number(curiosity.get("open_question_count")) / 64.0, 0.0, 1.0),
        _clamp(len(new_blocks) / 8.0, 0.0, 1.0) if isinstance(new_blocks, list) else 0.0,
        _clamp(len(new_entities) / 8.0, 0.0, 1.0) if isinstance(new_entities, list) else 0.0,
        _clamp(len(new_items) / 8.0, 0.0, 1.0) if isinstance(new_items, list) else 0.0,
    ])

    block_autonomy = observation.get("block_autonomy")
    if not isinstance(block_autonomy, dict):
        block_autonomy = {}
    resource_candidates = block_autonomy.get("candidates")
    if not isinstance(resource_candidates, list):
        resource_candidates = []
    category_codes = {"wood_raw": 0.25, "stone_raw": 0.5, "terrain": 0.75}
    for index in range(RESOURCE_TARGET_COUNT):
        candidate = resource_candidates[index] if index < len(resource_candidates) else None
        if not isinstance(candidate, dict):
            features.extend([0.0] * RESOURCE_FEATURES_PER_TARGET)
            continue
        target_position = candidate.get("position")
        if not isinstance(target_position, dict):
            target_position = {}
        features.extend([
            _clamp(_number(candidate.get("block_type")) / 4096.0, 0.0, 1.0),
            category_codes.get(str(candidate.get("category")), 0.0),
            _clamp((_number(target_position.get("x")) - _number(position.get("x"))) / 12.0, -1.0, 1.0),
            _clamp((_number(target_position.get("y")) - _number(position.get("y"))) / 12.0, -1.0, 1.0),
            _clamp((_number(target_position.get("z")) - _number(position.get("z"))) / 12.0, -1.0, 1.0),
            _clamp(_number(candidate.get("distance"), 12.0) / 12.0, 0.0, 1.0),
            1.0 if candidate.get("has_compatible_tool") is True else 0.0,
        ])

    crafting = observation.get("crafting")
    if not isinstance(crafting, dict):
        crafting = {}
    recipe_candidates = crafting.get("candidates")
    if not isinstance(recipe_candidates, list):
        recipe_candidates = []
    for index in range(RECIPE_TARGET_COUNT):
        candidate = recipe_candidates[index] if index < len(recipe_candidates) else None
        if not isinstance(candidate, dict):
            features.extend([0.0] * RECIPE_FEATURES_PER_TARGET)
            continue
        features.extend([
            _clamp(_number(candidate.get("output_id")) / 4096.0, 0.0, 1.0),
            _clamp(_number(candidate.get("current_count")) / 64.0, 0.0, 1.0),
            1.0 if candidate.get("already_known") is True else 0.0,
            1.0 if candidate.get("requires_table") is True else 0.0,
            _clamp(_number(candidate.get("ingredient_count")) / 16.0, 0.0, 1.0),
            1.0 if candidate.get("craftable") is True else 0.0,
        ])

    questions = curiosity.get("questions")
    if not isinstance(questions, list):
        questions = []
    question_kind_codes = {"block": 0.25, "entity": 0.5, "item": 0.75, "environment_pattern": 1.0}
    for index in range(QUESTION_TARGET_COUNT):
        question = questions[index] if index < len(questions) else None
        if not isinstance(question, dict):
            features.extend([0.0] * QUESTION_FEATURES_PER_TARGET)
            continue
        evidence = question.get("evidence")
        features.extend([
            question_kind_codes.get(str(question.get("kind")), 0.0),
            _clamp(_number(question.get("subject_type_id")) / 2048.0, 0.0, 1.0),
            _clamp(_number(question.get("attempts")) / 10.0, 0.0, 1.0),
            _clamp(len(evidence) / 8.0, 0.0, 1.0) if isinstance(evidence, list) else 0.0,
            1.0 if question.get("status") == "open" else 0.0,
        ])

    placement = observation.get("placement")
    if not isinstance(placement, dict):
        placement = {}
    placement_candidates = placement.get("candidates")
    if not isinstance(placement_candidates, list):
        placement_candidates = []
    for index in range(PLACEMENT_TARGET_COUNT):
        candidate = placement_candidates[index] if index < len(placement_candidates) else None
        if not isinstance(candidate, dict):
            features.extend([0.0] * PLACEMENT_FEATURES_PER_TARGET)
            continue
        target_position = candidate.get("target_position")
        if not isinstance(target_position, dict):
            target_position = {}
        face = candidate.get("face_vector")
        if not isinstance(face, dict):
            face = {}
        features.extend([
            _clamp((_number(target_position.get("x")) - _number(position.get("x"))) / 8.0, -1.0, 1.0),
            _clamp((_number(target_position.get("y")) - _number(position.get("y"))) / 4.0, -1.0, 1.0),
            _clamp((_number(target_position.get("z")) - _number(position.get("z"))) / 8.0, -1.0, 1.0),
            _clamp(_number(candidate.get("support_block_type")) / 16384.0, 0.0, 1.0),
            _clamp(_number(face.get("x")), -1.0, 1.0),
            _clamp(_number(face.get("y")), -1.0, 1.0),
            _clamp(_number(face.get("z")), -1.0, 1.0),
            _clamp(_number(candidate.get("distance"), 6.0) / 6.0, 0.0, 1.0),
        ])

    # Movement affordances are measurements, not instructions. The policy
    # receives terrain status for each relative direction and decides which
    # movement action to take.
    navigation = observation.get("navigation")
    if not isinstance(navigation, dict):
        navigation = {}
    paths = navigation.get("paths")
    if not isinstance(paths, dict):
        paths = {}
    features.extend([
        _clamp((_number(position.get("y"), 64.0) + 64.0) / 384.0, 0.0, 1.0),
        _clamp(_number(velocity.get("y")) / 0.5, -1.0, 1.0),
        _clamp(_number(environment.get("block_below_type_id")) / 16384.0, 0.0, 1.0),
    ])
    for direction in NAVIGATION_DIRECTION_NAMES:
        path = paths.get(direction)
        if not isinstance(path, dict):
            path = {}
        status = path.get("status")
        features.extend([
            1.0 if status == status_name else 0.0
            for status_name in NAVIGATION_PATH_STATUS_NAMES
        ])
        features.append(
            _clamp(_number(path.get("distance")) / 4.5, 0.0, 1.0)
        )

    memory_context = observation.get("memory_context")
    if not isinstance(memory_context, dict):
        memory_context = {}
    memory_features = memory_context.get("features")
    if not isinstance(memory_features, list):
        memory_features = []
    for index in range(MEMORY_SUMMARY_FEATURE_COUNT):
        value = memory_features[index] if index < len(memory_features) else 0.0
        features.append(_clamp(_number(value), 0.0, 1.0))

    entity_memory_features = memory_context.get("entity_features")
    if not isinstance(entity_memory_features, list):
        entity_memory_features = []
    for index in range(
        MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET
    ):
        value = (
            entity_memory_features[index]
            if index < len(entity_memory_features) else 0.0
        )
        features.append(_clamp(_number(value), 0.0, 1.0))

    # Environmental perception is evidence only. These features do not mask
    # actions or impose a survival priority.
    features.extend([
        1.0 if environment.get("is_in_water") is True else 0.0,
        1.0 if environment.get("is_underwater") is True else 0.0,
        _clamp(_number(environment.get("nearby_water_fraction")), 0.0, 1.0),
        1.0 if environment.get("is_in_lava") is True else 0.0,
        1.0 if environment.get("eyes_in_lava") is True else 0.0,
        _clamp(_number(environment.get("nearby_lava_fraction")), 0.0, 1.0),
        _clamp(_number(environment.get("fluid_sample_coverage")), 0.0, 1.0),
    ])

    status_effects = observation.get("status_effects")
    if not isinstance(status_effects, list):
        status_effects = []
    for index in range(STATUS_EFFECT_TARGET_COUNT):
        effect = status_effects[index] if index < len(status_effects) else None
        if not isinstance(effect, dict):
            features.extend([0.0] * STATUS_EFFECT_FEATURES_PER_TARGET)
            continue
        features.extend([
            _clamp(_number(effect.get("id")) / 256.0, 0.0, 1.0),
            _clamp(_number(effect.get("amplifier")) / 5.0, 0.0, 1.0),
            _clamp(_number(effect.get("duration")) / 12000.0, 0.0, 1.0),
        ])

    damage_sources = observation.get("recent_damage_sources")
    if not isinstance(damage_sources, list):
        damage_sources = []
    # The body reports oldest-to-newest; expose the most recent evidence first.
    for index in range(RECENT_DAMAGE_SOURCE_COUNT):
        source = damage_sources[-1 - index] if index < len(damage_sources) else None
        if not isinstance(source, dict):
            features.extend([0.0] * DAMAGE_SOURCE_FEATURES_PER_TARGET)
            continue
        features.extend([
            _clamp(_number(source.get("entity_type_id")) / 2048.0, 0.0, 1.0),
            _clamp(_number(source.get("age_ms")) / 6000.0, 0.0, 1.0),
            1.0 if source.get("username") or source.get("type") == "player" else 0.0,
        ])

    if len(features) != OBSERVATION_SIZE:
        raise RuntimeError(
            f"Encoded observation has {len(features)} features; expected {OBSERVATION_SIZE}."
        )
    return features
