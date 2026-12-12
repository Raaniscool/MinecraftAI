"use strict";

const EQUIPMENT_DESTINATIONS = Object.freeze([
  "hand",
  "head",
  "torso",
  "legs",
  "feet",
  "off-hand"
]);

function toInteractabilityRequest(action) {
  if (!action || typeof action !== "object" || typeof action.name !== "string") {
    throw new TypeError("An interaction action object is required.");
  }

  const request = { ...action };

  switch (action.name) {
    case "open_interactable":
      break;
    case "activate_block":
      request.target_index = action.activate_target_index;
      break;
    case "window_click":
      request.slot = action.window_slot;
      break;
    case "inventory_equip":
      request.slot = action.inventory_slot;
      request.destination = EQUIPMENT_DESTINATIONS[action.equipment_destination];
      break;
    case "inventory_unequip":
      request.destination = EQUIPMENT_DESTINATIONS[action.equipment_destination];
      break;
    case "inventory_select_hotbar":
      request.slot = action.hotbar_slot;
      break;
    case "window_close":
      break;
    default:
      throw new RangeError("Unsupported interaction action: " + action.name);
  }

  return request;
}

module.exports = {
  EQUIPMENT_DESTINATIONS,
  toInteractabilityRequest
};
