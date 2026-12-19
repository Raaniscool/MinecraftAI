"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const navigation = require("../src/navigation_safety");
const {
  isEntityAggressive,
  isHostileEntity,
  NAVIGATION_AVOID_ENTITY_NAMES,
  scanNavigation
} = navigation;

test("recognizes common hostile mobs but not players or passive mobs", () => {
  assert.equal(isHostileEntity({ name: "zombie", type: "mob" }), true);
  assert.equal(isHostileEntity({ name: "creeper", type: "mob" }), true);
  assert.equal(isHostileEntity({ name: "cow", type: "mob" }), false);
  assert.equal(isHostileEntity({ name: "zombie", type: "player", username: "zombie" }), false);
});

test("pathfinding affordance metadata distinguishes conditionally neutral mobs", () => {
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("zombie"), true);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("enderman"), false);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("spider"), false);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("zombified_piglin"), false);
});

test("conditionally neutral mobs require an explicit aggression signal", () => {
  const botEntity = { id: 1, username: "MINEBRAIN", type: "player" };
  for (const name of ["enderman", "spider", "zombified_piglin"]) {
    assert.equal(isHostileEntity({ name, type: "mob" }, botEntity), false);
  }

  const angryEnderman = { name: "enderman", type: "mob", isAngry: true };
  const targetedSpider = {
    name: "spider",
    type: "mob",
    target: botEntity
  };

  assert.equal(isEntityAggressive(angryEnderman, botEntity), true);
  assert.equal(isHostileEntity(angryEnderman, botEntity), true);
  assert.equal(isHostileEntity(targetedSpider, botEntity), true);
});

test("does not infer neutral aggression from version-specific numeric metadata indexes", () => {
  const enderman = { name: "enderman", type: "mob", metadata: [true, 1, 0] };
  assert.equal(isHostileEntity(enderman), false);
});

test("navigation safety module exposes perception but no gameplay override selector", () => {
  assert.equal(typeof navigation.selectSafetyOverride, "undefined");
  assert.equal(typeof navigation.shouldEvadeThreat, "undefined");
  assert.equal(typeof navigation.shouldEmergencyRetreat, "undefined");
});

test("scans supported paths and identifies a drop ahead", () => {
  const position = {
    x: 0,
    y: 64,
    z: 0,
    offset(dx, dy, dz) {
      return {
        x: this.x + dx,
        y: this.y + dy,
        z: this.z + dz,
        offset: this.offset
      };
    }
  };

  const bot = {
    entity: { position, yaw: 0 },
    blockAt(point) {
      const y = Math.floor(point.y);
      const z = Math.floor(point.z);
      if (y >= 64) return { name: "air", boundingBox: "empty" };
      if (z > 0 && y <= 63) return { name: "air", boundingBox: "empty" };
      return { name: "stone", boundingBox: "block" };
    }
  };

  const scan = scanNavigation(bot);
  assert.equal(scan.paths.forward.status, "drop");
  assert.equal(scan.paths.left.status, "clear");
  assert.equal(scan.paths.right.status, "clear");
  assert.equal(scan.paths.back.status, "clear");
});
