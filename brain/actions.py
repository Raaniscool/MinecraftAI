"""Shared action vocabulary and dynamic affordance masks for MINEBRAIN."""
from __future__ import annotations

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
)

PARAMETER_HEAD_SIZES = {
    "target_index": 8,
    "window_slot": 90,
    "mouse_button": 2,
    "inventory_slot": 46,
    "equipment_destination": 6,
    "hotbar_slot": 9,
}

ACTION_PARAMETER_HEADS = {
    "open_interactable": ("target_index",),
    "window_click": ("window_slot", "mouse_button"),
    "inventory_equip": ("inventory_slot", "equipment_destination"),
    "inventory_unequip": ("equipment_destination",),
    "inventory_select_hotbar": ("hotbar_slot",),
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


def build_action_masks(observation: dict) -> dict[str, list[bool]]:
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
    for candidate in candidates[: len(target_mask)]:
        if not isinstance(candidate, dict):
            continue
        index = candidate.get("index")
        if (
            isinstance(index, int)
            and 0 <= index < len(target_mask)
            and candidate.get("implemented") is True
            and candidate.get("available_operation") == "open_container"
            and isinstance(candidate.get("distance"), (int, float))
            and 0.0 <= float(candidate.get("distance")) <= 4.5
        ):
            target_mask[index] = True

    action_mask[ACTION_NAMES.index("open_interactable")] = (
        not is_open and any(target_mask)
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
    for entry in inventory_slots:
        if not isinstance(entry, dict):
            continue
        slot = entry.get("slot")
        item = entry.get("item")
        if (
            isinstance(slot, int)
            and 9 <= slot <= 44
            and _is_item(item)
            and 0 <= slot < len(inventory_slot_mask)
        ):
            inventory_slot_mask[slot] = True
    action_mask[ACTION_NAMES.index("inventory_equip")] = any(inventory_slot_mask)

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

    hotbar_mask = [True] * PARAMETER_HEAD_SIZES["hotbar_slot"]
    mouse_button_mask = [True] * PARAMETER_HEAD_SIZES["mouse_button"]

    return {
        "action": action_mask,
        "target_index": target_mask,
        "window_slot": window_slot_mask,
        "mouse_button": mouse_button_mask,
        "inventory_slot": inventory_slot_mask,
        "equipment_destination": [True] * PARAMETER_HEAD_SIZES["equipment_destination"],
        "hotbar_slot": hotbar_mask,
    }
