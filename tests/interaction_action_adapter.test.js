"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  EQUIPMENT_DESTINATIONS,
  toInteractabilityRequest
} = require("../src/interaction_action_adapter");

test("maps a neural target index to a generic interactability request", () => {
  const request = toInteractabilityRequest({
    name: "open_interactable",
    target_index: 3
  });
  assert.equal(request.target_index, 3);
});

test("maps window click arguments without changing the neural choices", () => {
  const request = toInteractabilityRequest({
    name: "window_click",
    window_slot: 41,
    mouse_button: 1
  });
  assert.equal(request.slot, 41);
  assert.equal(request.mouse_button, 1);
});

test("maps inventory source slots and equipment destination indices", () => {
  const request = toInteractabilityRequest({
    name: "inventory_equip",
    inventory_slot: 38,
    equipment_destination: 4
  });
  assert.equal(request.slot, 38);
  assert.equal(request.destination, "feet");
  assert.equal(EQUIPMENT_DESTINATIONS[5], "off-hand");
});

test("maps unequip and hotbar parameter heads", () => {
  const unequip = toInteractabilityRequest({
    name: "inventory_unequip",
    equipment_destination: 1
  });
  assert.equal(unequip.destination, "head");

  const hotbar = toInteractabilityRequest({
    name: "inventory_select_hotbar",
    hotbar_slot: 8
  });
  assert.equal(hotbar.slot, 8);
});

test("rejects unknown action names", () => {
  assert.throws(
    () => toInteractabilityRequest({ name: "smelt_ore" }),
    /Unsupported interaction action/
  );
});


test("maps neural block activation target to the current observed candidate", () => {
  const request = toInteractabilityRequest({
    name: "activate_block",
    activate_target_index: 5
  });
  assert.equal(request.target_index, 5);
});
