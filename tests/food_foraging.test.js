"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  getSweetBerryBushAge,
  isRipeSweetBerryBush,
  findNearestRipeSweetBerryBush
} = require("../src/food_foraging");

function makeBlock(age, x, visible = true) {
  return {
    name: "sweet_berry_bush",
    position: {
      x, y: 64, z: 0,
      distanceTo(other) {
        const dx = x - other.x;
        const dy = 64 - other.y;
        const dz = -other.z;
        return Math.sqrt(dx * dx + dy * dy + dz * dz);
      }
    },
    getProperties() {
      return { age };
    },
    visible
  };
}

test("only berry bushes at ripe growth stages are eligible", () => {
  assert.equal(getSweetBerryBushAge(makeBlock(1, 1)), 1);
  assert.equal(isRipeSweetBerryBush(makeBlock(1, 1)), false);
  assert.equal(isRipeSweetBerryBush(makeBlock(2, 1)), true);
  assert.equal(isRipeSweetBerryBush(makeBlock(3, 1)), true);
  assert.equal(isRipeSweetBerryBush({ name: "oak_log" }), false);
  assert.equal(isRipeSweetBerryBush({
    name: "sweet_berry_bush",
    getProperties() { throw new Error("unavailable"); }
  }), false);
});

test("selects the nearest visible ripe berry bush and ignores unripe or hidden ones", () => {
  const blocks = [
    makeBlock(1, 1),
    makeBlock(3, 9, false),
    makeBlock(2, 7),
    makeBlock(3, 3)
  ];
  const bot = {
    entity: { position: { x: 0, y: 64, z: 0 } },
    registry: { blocksByName: { sweet_berry_bush: { id: 901 } } },
    findBlocks({ matching, maxDistance, count }) {
      assert.equal(matching, 901);
      assert.equal(maxDistance, 32);
      assert.equal(count, 64);
      return blocks.map(block => ({
        x: block.position.x,
        y: block.position.y,
        z: block.position.z,
        floored() { return this; }
      }));
    },
    blockAt(position) {
      return blocks.find(block => block.position.x === position.x) || null;
    },
    canSeeBlock(block) {
      return block.visible !== false;
    }
  };

  const result = findNearestRipeSweetBerryBush(bot);
  assert.ok(result);
  assert.equal(result.block.position.x, 3);
  assert.equal(result.age, 3);
  assert.equal(result.distance, 3);
});

test("rejects missing registry data and enforces a bounded scan range", () => {
  assert.equal(findNearestRipeSweetBerryBush(null), null);
  const bot = {
    entity: { position: { x: 0, y: 64, z: 0 } },
    registry: { blocksByName: {} },
    findBlocks() { throw new Error("must not be called"); },
    blockAt() { return null; }
  };
  assert.equal(findNearestRipeSweetBerryBush(bot), null);
});
