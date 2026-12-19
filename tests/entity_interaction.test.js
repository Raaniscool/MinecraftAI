"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { activateEntity, isInteractableEntity } = require("../src/entity_interaction");

function makeBot() {
  const makePosition = (x, y, z) => ({
    x, y, z,
    distanceTo(other) {
      return Math.hypot(this.x - other.x, this.y - other.y, this.z - other.z);
    }
  });
  const villager = { id: 7, name: "villager", type: "mob", position: makePosition(2, 64, 0) };
  const player = {
    id: 8, name: "player", username: "another-player", type: "player",
    position: makePosition(1, 64, 0)
  };
  const zombie = { id: 9, name: "zombie", type: "mob", position: makePosition(1, 64, 0) };
  return {
    entity: { position: makePosition(0, 64, 0) },
    entities: { 7: villager, 8: player, 9: zombie },
    activated: null,
    canSeeEntity: () => true,
    async activateEntity(entity) { this.activated = entity.id; }
  };
}

test("interaction eligibility does not use a peaceful-mob or hostile-mob list", () => {
  const bot = makeBot();
  assert.equal(isInteractableEntity(bot.entities[7]), true);
  assert.equal(isInteractableEntity(bot.entities[9]), true);
  assert.equal(isInteractableEntity(bot.entities[8]), false);
});

test("executes the exact entity selected by the policy", async () => {
  const bot = makeBot();
  const result = await activateEntity(bot, 9);
  assert.equal(result.success, true);
  assert.equal(result.entity_id, 9);
  assert.equal(bot.activated, 9);
});

test("refuses players, invisible targets, and targets outside reach", async () => {
  const bot = makeBot();
  assert.equal((await activateEntity(bot, 8)).reason, "entity_not_interactable");
  bot.canSeeEntity = entity => entity.id !== 7;
  assert.equal((await activateEntity(bot, 7)).reason, "entity_not_visible");
  bot.canSeeEntity = () => true;
  bot.entities[9].position = { x: 8, y: 64, z: 0, distanceTo() { return 8; } };
  assert.equal((await activateEntity(bot, 9)).reason, "entity_too_far");
  assert.equal(bot.activated, null);
});

test("reports activation API absence without selecting another entity", async () => {
  const bot = makeBot();
  delete bot.activateEntity;
  assert.equal((await activateEntity(bot, 7)).reason, "entity_activation_unavailable");
});
