"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { scanNavigation } = require("../src/navigation_sensors");

test("reports an unknown terrain scan when the bot is not ready", () => {
  const scan = scanNavigation(null);
  for (const direction of ["forward", "left", "right", "back"]) {
    assert.equal(scan.paths[direction].status, "unknown");
  }
});

test("scans terrain affordances without classifying nearby entities", () => {
  const position = {
    x: 0, y: 64, z: 0,
    offset(dx, dy, dz) {
      return { x: this.x + dx, y: this.y + dy, z: this.z + dz, offset: this.offset };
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
  assert.equal(Object.hasOwn(scan, "nearest_hostile"), false);
  assert.equal(Object.hasOwn(scan, "hostile_count"), false);
});
