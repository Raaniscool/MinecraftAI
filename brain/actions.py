"""Shared action vocabulary and dynamic affordance masks for MINEBRAIN."""
from __future__ import annotations

import math

ACTION_NAMES = (
    "idle",
    "forward",
    "backward",
    "strafe_left",
    "strafe_right",
    "jump",
    "forward_jump",
    "look_left",
    "look_right",
    "open_interactable",
    "window_click",
    "window_close",
    "inventory_equip",
    "inventory_unequip",
    "inventory_select_hotbar",
    "activate_block",
    "interact_entity",
    "craft_item",
    "gather_resource",
    "eat_food",
    "investigate",
    "attack_entity",
    "place_block",
    "sneak_forward",
    "sprint_forward",
    "sneak",
    "backward_jump",
    "sneak_backward",
    "sneak_left",
    "sneak_right",
    "sprint_left",
    "sprint_right",
    "sprint_jump",
    "look_up",
    "look_down",
    "swim_up",
    "swim_down",
)

# Living non-player mob categories in minecraft-data. "living" is
# deliberately excluded because it also includes armor stands/mannequins.
ATTACKABLE_ENTITY_TYPES = frozenset({
    "ambient",
    "animal",
    "hostile",
    "mob",
    "passive",
    "water_creature",
})

PARAMETER_HEAD_SIZES = {
    "target_index": 8,
    "window_slot": 90,
    "mouse_button": 2,
    "inventory_slot": 46,
    "equipment_destination": 6,
    "hotbar_slot": 9,
    "activate_target_index": 8,
    "entity_index": 8,
}

ACTION_PARAMETER_HEADS = {
    "open_interactable": ("target_index",),
    "window_click": ("window_slot", "mouse_button"),
    "inventory_equip": ("inventory_slot", "equipment_destination"),
    "inventory_unequip": ("equipment_destination",),
    "inventory_select_hotbar": ("hotbar_slot",),
    "activate_block": ("activate_target_index",),
    "interact_entity": ("entity_index",),
    "attack_entity": ("entity_index",),
    "place_block": ("target_index", "inventory_slot"),
    "eat_food": ("inventory_slot",),
    "craft_item": ("target_index",),
    "gather_resource": ("target_index",),
    "investigate": ("target_index",),
}

EQUIPMENT_DESTINATIONS = (
    "hand",
    "head",
    "torso",
    "legs",
    "feet",
    "off-hand",
)


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def _is_item(value: object) -> bool:
    return isinstance(value, dict) and isinstance(value.get("name"), str)


def _has_positive_count(value: object) -> bool:
    if isinstance(value, bool):
        return False
    try:
        count = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(count) and count > 0


def _is_valid_placement_candidate(candidate: object) -> bool:
    if not isinstance(candidate, dict):
        return False
    target = candidate.get("target_position")
    support = candidate.get("support_position")
    face = candidate.get("face_vector")
    if not all(isinstance(value, dict) for value in (target, support, face)):
        return False
    try:
        target_xyz = tuple(target[key] for key in ("x", "y", "z"))
        support_xyz = tuple(support[key] for key in ("x", "y", "z"))
        face_xyz = tuple(face[key] for key in ("x", "y", "z"))
        distance = candidate.get("distance")
    except (KeyError, TypeError):
        return False
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in (*target_xyz, *support_xyz, *face_xyz)
    ):
        return False
    if any(not float(value).is_integer() for value in (*target_xyz, *support_xyz)):
        return False
    if tuple(int(value) for value in face_xyz) not in {
        (1, 0, 0), (-1, 0, 0), (0, 1, 0),
        (0, -1, 0), (0, 0, 1), (0, 0, -1),
    }:
        return False
    if tuple(target_xyz[index] for index in range(3)) != tuple(
        support_xyz[index] + face_xyz[index] for index in range(3)
    ):
        return False
    if isinstance(distance, bool) or not isinstance(distance, (int, float)):
        return False
    return math.isfinite(float(distance)) and 0.0 <= float(distance) <= 4.5


def build_action_masks(
    observation: dict,
    *,
    action_name: str | None = None,
) -> dict[str, list[bool]]:
    """Build bounded action/parameter masks only from observed affordances.

    These masks prevent invalid target indices, out-of-range clicks, and
    empty inventory/equipment operations. They do not choose goals or items.
    """
    if not isinstance(observation, dict):
        observation = {}

    interaction = observation.get("interaction")
    if not isinstance(interaction, dict):
        interaction = {}
    candidates = _as_list(interaction.get("candidates"))
    window = interaction.get("window")
    if not isinstance(window, dict):
        window = {}
    is_open = window.get("is_open") is True

    inventory = observation.get("inventory")
    if not isinstance(inventory, dict):
        inventory = {}
    inventory_slots = _as_list(inventory.get("slots"))

    action_mask = [True] * len(ACTION_NAMES)
    target_mask = [False] * PARAMETER_HEAD_SIZES["target_index"]
    activate_target_mask = [False] * PARAMETER_HEAD_SIZES["activate_target_index"]
    entity_mask = [False] * PARAMETER_HEAD_SIZES["entity_index"]
    for candidate in candidates[: len(target_mask)]:
        if not isinstance(candidate, dict):
            continue
        index = candidate.get("index")
        if (
            isinstance(index, int)
            and 0 <= index < len(target_mask)
            and candidate.get("implemented") is True
            and candidate.get("available_operation") in {
                "open_container",
                "open_block",
                "open_furnace",
                "open_anvil",
                "open_enchantment_table",
            }
            and isinstance(candidate.get("distance"), (int, float))
            and 0.0 <= float(candidate.get("distance")) <= 4.5
        ):
            target_mask[index] = True

    action_mask[ACTION_NAMES.index("open_interactable")] = (
        not is_open and any(target_mask)
    )

    for candidate in candidates[: len(activate_target_mask)]:
        if not isinstance(candidate, dict):
            continue
        index = candidate.get("index")
        if (
            isinstance(index, int)
            and 0 <= index < len(activate_target_mask)
            and candidate.get("implemented") is True
            and candidate.get("available_operation") == "activate_block"
            and isinstance(candidate.get("distance"), (int, float))
            and 0.0 <= float(candidate.get("distance")) <= 4.5
        ):
            activate_target_mask[index] = True
    action_mask[ACTION_NAMES.index("activate_block")] = (
        not is_open and any(activate_target_mask)
    )

    nearby_entities = _as_list(observation.get("nearby_entities"))
    interactable_entity_available = False
    attackable_entity_available = False
    for index, entity in enumerate(nearby_entities[: len(entity_mask)]):
        if not isinstance(entity, dict):
            continue
        distance = entity.get("distance")
        entity_id = entity.get("entity_id")
        valid_identity = (
            isinstance(entity_id, int)
            and not isinstance(entity_id, bool)
            and isinstance(distance, (int, float))
            and not isinstance(distance, bool)
            and math.isfinite(float(distance))
            and 0.0 <= float(distance) <= 4.5
        )
        entity_type = entity.get("type")
        is_attackable_mob = (
            not entity.get("username")
            and isinstance(entity_type, str)
            and entity_type in ATTACKABLE_ENTITY_TYPES
        )
        if valid_identity and entity.get("interactable") is True:
            interactable_entity_available = True
        if valid_identity and is_attackable_mob:
            attackable_entity_available = True
        selected_target = (
            is_attackable_mob
            if action_name == "attack_entity"
            else entity.get("interactable") is True
        )
        if valid_identity and selected_target:
            entity_mask[index] = True
    action_mask[ACTION_NAMES.index("interact_entity")] = (
        not is_open and interactable_entity_available
    )

    reported_window_slots = window.get("slot_count")
    if is_open:
        window_slot_count = (
            reported_window_slots
            if isinstance(reported_window_slots, int)
            else len(_as_list(window.get("slots")))
        )
    else:
        window_slot_count = len(inventory_slots)
    window_slot_count = max(0, min(
        PARAMETER_HEAD_SIZES["window_slot"], window_slot_count
    ))
    window_slot_mask = [
        index < window_slot_count
        for index in range(PARAMETER_HEAD_SIZES["window_slot"])
    ]
    action_mask[ACTION_NAMES.index("window_click")] = window_slot_count > 0
    action_mask[ACTION_NAMES.index("window_close")] = is_open

    inventory_slot_mask = [False] * PARAMETER_HEAD_SIZES["inventory_slot"]
    food_slot_mask = [False] * PARAMETER_HEAD_SIZES["inventory_slot"]
    for entry in inventory_slots:
        if not isinstance(entry, dict):
            continue
        slot = entry.get("slot")
        item = entry.get("item")
        if not isinstance(slot, int) or not 0 <= slot < len(inventory_slot_mask):
            continue
        if 9 <= slot <= 44 and _is_item(item):
            inventory_slot_mask[slot] = True
        if (
            9 <= slot <= 44
            and _is_item(item)
            and item.get("is_food") is True
            and _has_positive_count(item.get("count", 0))
        ):
            food_slot_mask[slot] = True
    action_mask[ACTION_NAMES.index("inventory_equip")] = any(inventory_slot_mask)
    if action_name == "eat_food":
        inventory_slot_mask = food_slot_mask

    equipment = inventory.get("equipment")
    if not isinstance(equipment, dict):
        equipment = {}
    equipped_values = (
        equipment.get("main_hand"),
        equipment.get("helmet"),
        equipment.get("chestplate"),
        equipment.get("leggings"),
        equipment.get("boots"),
        equipment.get("offhand"),
    )
    equipment_mask = [value is not None for value in equipped_values]
    action_mask[ACTION_NAMES.index("inventory_unequip")] = any(equipment_mask)
    # Equip may target any destination; unequip must target an occupied one.
    equipment_destination_mask = (
        equipment_mask
        if action_name == "inventory_unequip"
        else [True] * PARAMETER_HEAD_SIZES["equipment_destination"]
    )

    hotbar_mask = [True] * PARAMETER_HEAD_SIZES["hotbar_slot"]
    mouse_button_mask = [True] * PARAMETER_HEAD_SIZES["mouse_button"]

    placement = observation.get("placement")
    if not isinstance(placement, dict):
        placement = {}
    placement_candidates = _as_list(placement.get("candidates"))
    placement_inventory_candidates = _as_list(placement.get("inventory_candidates"))
    placement_inventory_mask = [False] * PARAMETER_HEAD_SIZES["inventory_slot"]
    inventory_by_slot = {
        entry.get("slot"): entry.get("item")
        for entry in inventory_slots
        if isinstance(entry, dict) and isinstance(entry.get("slot"), int)
    }
    for candidate in placement_inventory_candidates:
        if not isinstance(candidate, dict):
            continue
        slot = candidate.get("slot")
        item_name = candidate.get("item_name")
        item_type = candidate.get("item_type")
        count = candidate.get("count")
        observed_item = inventory_by_slot.get(slot)
        if (
            isinstance(slot, int)
            and not isinstance(slot, bool)
            and 9 <= slot <= 45
            and isinstance(item_name, str)
            and isinstance(item_type, int)
            and not isinstance(item_type, bool)
            and _has_positive_count(count)
            and _is_item(observed_item)
            and observed_item.get("name") == item_name
            and observed_item.get("type") == item_type
            and _has_positive_count(observed_item.get("count", 0))
        ):
            placement_inventory_mask[slot] = True

    valid_placement_candidates = [
        _is_valid_placement_candidate(candidate)
        for candidate in placement_candidates[:PARAMETER_HEAD_SIZES["target_index"]]
    ]
    action_mask[ACTION_NAMES.index("place_block")] = (
        not is_open
        and any(valid_placement_candidates)
        and any(placement_inventory_mask)
    )
    if action_name == "place_block":
        target_mask = [
            index < len(valid_placement_candidates) and valid_placement_candidates[index]
            for index in range(PARAMETER_HEAD_SIZES["target_index"])
        ]
        inventory_slot_mask = placement_inventory_mask

    crafting = observation.get("crafting")
    if not isinstance(crafting, dict):
        crafting = {}
    block_autonomy = observation.get("block_autonomy")
    if not isinstance(block_autonomy, dict):
        block_autonomy = {}
    curiosity = observation.get("curiosity")
    if not isinstance(curiosity, dict):
        curiosity = {}

    recipe_candidates = _as_list(crafting.get("candidates"))
    resource_candidates = _as_list(block_autonomy.get("candidates"))
    questions = _as_list(curiosity.get("questions"))

    action_mask[ACTION_NAMES.index("craft_item")] = (
        not is_open and any(isinstance(candidate, dict) for candidate in recipe_candidates[:8])
    )
    action_mask[ACTION_NAMES.index("gather_resource")] = (
        not is_open and any(isinstance(candidate, dict) for candidate in resource_candidates[:8])
    )

    action_mask[ACTION_NAMES.index("eat_food")] = not is_open and any(food_slot_mask)
    action_mask[ACTION_NAMES.index("investigate")] = (
        not is_open and any(isinstance(question, dict) for question in questions[:8])
    )

    if action_name == "craft_item":
        target_mask = [index < min(8, len(recipe_candidates)) and isinstance(recipe_candidates[index], dict)
                       for index in range(PARAMETER_HEAD_SIZES["target_index"])]
    elif action_name == "gather_resource":
        target_mask = [index < min(8, len(resource_candidates)) and isinstance(resource_candidates[index], dict)
                       for index in range(PARAMETER_HEAD_SIZES["target_index"])]
    elif action_name == "investigate":
        target_mask = [index < min(8, len(questions)) and isinstance(questions[index], dict)
                       for index in range(PARAMETER_HEAD_SIZES["target_index"])]

    action_mask[ACTION_NAMES.index("attack_entity")] = (
        not is_open and (
            any(entity_mask) if action_name == "attack_entity"
            else attackable_entity_available
        )
    )

    if is_open:
        # The body rejects direct movement/look and world actions while a
        # window is open. Keep only actions that the interaction executor
        # can actually complete in this state.
        window_safe_actions = {
            "idle",
            "window_click",
            "window_close",
            "inventory_select_hotbar",
            "inventory_equip",
            "inventory_unequip",
        }
        for index, name in enumerate(ACTION_NAMES):
            if name not in window_safe_actions:
                action_mask[index] = False

    return {
        "action": action_mask,
        "target_index": target_mask,
        "activate_target_index": activate_target_mask,
        "entity_index": entity_mask,
        "window_slot": window_slot_mask,
        "mouse_button": mouse_button_mask,
        "inventory_slot": inventory_slot_mask,
        "equipment_destination": equipment_destination_mask,
        "hotbar_slot": hotbar_mask,
    }
