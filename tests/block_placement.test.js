"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { Vec3 } = require("vec3");

const {
  findPlaceableInventoryCandidates,
  findPlacementCandidates,
  placeSelectedBlock
} = require("../src/block_placement");

function block(name, type, position, boundingBox = "block") {
  return { name, type, position, boundingBox };
}

function makeBot() {
  const supportPosition = new Vec3(0, 64, 0);
  const targetPosition = new Vec3(1, 64, 0);
  const support = block("stone", 1, supportPosition);
  const air = block("air", 0, targetPosition, "empty");
  const placed = block("oak_planks", 5, targetPosition);
  const positions = new Map([
    ["0,64,0", support],
    ["1,64,0", air]
  ]);
  const bot = {
    entity: { position: new Vec3(0.5, 64, 1.5) },
    registry: {
      blocksByName: {
        stone: { id: 1, boundingBox: "block" },
        oak_planks: { id: 5, boundingBox: "block" },
        torch: { id: 6, boundingBox: "empty" }
      }
    },
    inventory: {
      slots: Array(46).fill(null)
    },
    heldItem: null,
    equipped: [],
    placementCalls: [],
    findBlocks() { return [supportPosition]; },
    blockAt(position) {
      return positions.get([position.x, position.y, position.z].join(",")) || air;
    },
    canSeeBlock() { return true; },
    async equip(item, destination) {
      this.equipped.push({ name: item.name, slot: item.slot, destination });
      this.heldItem = item;
    },
    async placeBlock(reference, face) {
      this.placementCalls.push({
        support: reference.name,
        face: { x: face.x, y: face.y, z: face.z }
      });
      positions.set("1,64,0", placed);
    },
    async waitForTicks() {}
  };
  bot.inventory.slots[36] = { name: "oak_planks", type: 5, count: 8, slot: 36 };
  bot.inventory.slots[37] = { name: "torch", type: 50, count: 4, slot: 37 };
  bot.inventory.slots[38] = { name: "bread", type: 297, count: 2, slot: 38 };
  bot.inventory.slots[45] = { name: "oak_planks", type: 5, count: 4, slot: 45 };
  return bot;
}

test("perception offers adjacent empty positions supported by visible solid blocks", () => {
  const bot = makeBot();
  const candidates = findPlacementCandidates(bot);

  assert.ok(candidates.length > 0);
  assert.ok(candidates.length <= 8);
  assert.deepEqual(candidates.map(candidate => candidate.index), candidates.map((_, index) => index));
  assert.equal(candidates[0].support_block_name, "stone");
  assert.ok(candidates.every(candidate =>
    candidate.target_position &&
    candidate.support_position &&
    candidate.face_vector
  ));
});

test("placement perception excludes air positions intersecting the player's bounding box", () => {
  const bot = makeBot();
  const supportPosition = new Vec3(-1, 64, 0);
  const support = block("stone", 1, supportPosition);
  bot.entity.position = new Vec3(0, 64, 0);
  bot.findBlocks = () => [supportPosition];
  bot.blockAt = position => {
    if (position.x === -1 && position.y === 64 && position.z === 0) return support;
    return block("air", 0, new Vec3(position.x, position.y, position.z), "empty");
  };

  const candidates = findPlacementCandidates(bot);
  assert.ok(candidates.length > 0);
  assert.equal(candidates.some(candidate =>
    candidate.target_position.x === 0 &&
    candidate.target_position.y === 64 &&
    candidate.target_position.z === 0
  ), false);
});

test("executor refuses a target that intersects the player's bounding box", async () => {
  const bot = makeBot();
  bot.entity.position = new Vec3(0, 64, 0);
  const supportPosition = new Vec3(-1, 64, 0);
  const support = block("stone", 1, supportPosition);
  bot.blockAt = position => {
    if (position.x === -1 && position.y === 64 && position.z === 0) return support;
    return block("air", 0, new Vec3(position.x, position.y, position.z), "empty");
  };
  const candidate = {
    target_position: { x: 0, y: 64, z: 0 },
    support_position: { x: -1, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 },
    distance: 0.5
  };

  const result = await placeSelectedBlock(bot, 36, candidate);
  assert.equal(result.reason, "placement_target_occupied_by_player");
  assert.equal(bot.equipped.length, 0);
  assert.equal(bot.placementCalls.length, 0);
});

test("inventory perception exposes registry-backed block items, including non-full blocks", () => {
  const bot = makeBot();
  const candidates = findPlaceableInventoryCandidates(bot);

  assert.deepEqual(candidates, [
    {
      slot: 36,
      item_name: "oak_planks",
      item_type: 5,
      count: 8
    },
    {
      slot: 37,
      item_name: "torch",
      item_type: 50,
      count: 4
    },
    {
      slot: 45,
      item_name: "oak_planks",
      item_type: 5,
      count: 4
    }
  ]);
});

test("executor places the exact selected block at the exact selected location", async () => {
  const bot = makeBot();
  const candidate = {
    index: 0,
    target_position: { x: 1, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 },
    distance: 1
  };

  const result = await placeSelectedBlock(bot, 36, candidate);
  assert.equal(result.success, true);
  assert.equal(result.item_name, "oak_planks");
  assert.deepEqual(bot.equipped, [{
    name: "oak_planks",
    slot: 36,
    destination: "hand"
  }]);
  assert.deepEqual(bot.placementCalls, [{
    support: "stone",
    face: { x: 1, y: 0, z: 0 }
  }]);
});

test("executor can place from the offhand inventory slot", async () => {
  const bot = makeBot();
  const candidate = {
    target_position: { x: 1, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 },
    distance: 1
  };
  const result = await placeSelectedBlock(bot, 45, candidate);
  assert.equal(result.success, true);
  assert.equal(result.inventory_slot, 45);
  assert.equal(bot.equipped[0].name, "oak_planks");
});

test("executor rejects non-block slots and stale support or occupied targets", async () => {
  const bot = makeBot();
  const candidate = {
    index: 0,
    target_position: { x: 1, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 }
  };

  assert.equal((await placeSelectedBlock(bot, 38, candidate)).reason,
    "selected_slot_has_no_placeable_block");
  assert.equal((await placeSelectedBlock(bot, 8, candidate)).reason,
    "invalid_block_inventory_slot");

  bot.blockAt = position => {
    if (position.x === 0 && position.y === 64 && position.z === 0) {
      return block("dirt", 3, new Vec3(0, 64, 0));
    }
    return block("air", 0, new Vec3(1, 64, 0), "empty");
  };
  assert.equal((await placeSelectedBlock(bot, 36, candidate)).reason,
    "placement_support_changed");

  bot.blockAt = position => {
    if (position.x === 0) return block("stone", 1, new Vec3(0, 64, 0));
    return block("dirt", 3, new Vec3(1, 64, 0));
  };
  assert.equal((await placeSelectedBlock(bot, 36, candidate)).reason,
    "placement_target_no_longer_empty");
  assert.equal(bot.placementCalls.length, 0);
});

test("executor rejects placement targets outside live reach", async () => {
  const bot = makeBot();
  bot.entity.position = new Vec3(20, 64, 20);
  const candidate = {
    target_position: { x: 1, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 }
  };
  assert.equal((await placeSelectedBlock(bot, 36, candidate)).reason,
    "placement_target_out_of_reach");
  assert.equal(bot.placementCalls.length, 0);
});

test("executor rejects a target that does not match the selected support face", async () => {
  const bot = makeBot();
  const candidate = {
    target_position: { x: 2, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 0, z: 0 }
  };
  assert.equal((await placeSelectedBlock(bot, 36, candidate)).reason,
    "invalid_placement_geometry");
  assert.equal(bot.placementCalls.length, 0);
});

test("executor rejects an invalid face vector", async () => {
  const bot = makeBot();
  const candidate = {
    target_position: { x: 1, y: 64, z: 0 },
    support_position: { x: 0, y: 64, z: 0 },
    support_block_name: "stone",
    support_block_type: 1,
    face_vector: { x: 1, y: 1, z: 0 }
  };
  assert.equal((await placeSelectedBlock(bot, 36, candidate)).reason,
    "invalid_placement_geometry");
  assert.equal(bot.placementCalls.length, 0);
});
