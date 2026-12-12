"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  activateSafeEntity,
  findSafeInteractableEntities,
  isSafeInteractableEntity
} = require("../src/entity_interaction");

function makeBot() {
  const villager = {
    id: 7,
    name: "villager",
    type: "mob",
    position: { x: 2, y: 64, z: 0, distanceTo(other) {
      return Math.hypot(this.x - other.x, this.y - other.y, this.z - other.z);
    } }
  };
  const player = {
    id: 8,
    name: "player",
    username: "another-player",
    type: "player",
    position: { x: 1, y: 64, z: 0, distanceTo() { return 1; } }
  };
  const zombie = {
    id: 9,
    name: "zombie",
    type: "mob",
    position: { x: 1, y: 64, z: 0, distanceTo() { return 1; } }
  };
  const bot = {
    entity: { position: { x: 0, y: 64, z: 0 } },
    entities: { 7: villager, 8: player, 9: zombie },
    activated: null,
    canSeeEntity: () => true,
    async activateEntity(entity) { this.activated = entity.id; }
  };
  return bot;
}

test("only allowlisted non-hostile non-player entities are interactable", () => {
  const bot = makeBot();
  assert.equal(isSafeInteractableEntity(bot.entities[7]), true);
  assert.equal(isSafeInteractableEntity(bot.entities[8]), false);
  assert.equal(isSafeInteractableEntity(bot.entities[9]), false);
});

test("lists safe entities in range and excludes players and hostile mobs", () => {
  const bot = makeBot();
  const candidates = findSafeInteractableEntities(bot);
  assert.deepEqual(candidates.map(entry => entry.entity_id), [7]);
  assert.equal(candidates[0].interactable, true);
});

test("activates a visible allowlisted entity", async () => {
  const bot = makeBot();
  const result = await activateSafeEntity(bot, 7);
  assert.equal(result.success, true);
  assert.equal(bot.activated, 7);
});

test("refuses player and hostile entity activation", async () => {
  const bot = makeBot();
  const player = await activateSafeEntity(bot, 8);
  const zombie = await activateSafeEntity(bot, 9);
  assert.equal(player.success, false);
  assert.equal(zombie.success, false);
  assert.equal(bot.activated, null);
});
