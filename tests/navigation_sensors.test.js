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
      if (z < 0 && y <= 63) return { name: "air", boundingBox: "empty" };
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

test("maps terrain directions to Mineflayer yaw at all cardinal headings", () => {
  const headings = [0, Math.PI / 2, Math.PI, Math.PI * 1.5];
  const directionNames = ["forward", "left", "right", "back"];

  for (const yaw of headings) {
    const vectors = {
      forward: { x: -Math.sin(yaw), z: -Math.cos(yaw) },
      left: { x: -Math.cos(yaw), z: Math.sin(yaw) },
      right: { x: Math.cos(yaw), z: -Math.sin(yaw) },
      back: { x: Math.sin(yaw), z: Math.cos(yaw) }
    };

    for (const expectedDirection of directionNames) {
      const vector = vectors[expectedDirection];
      const hazardX = Math.floor(vector.x * 1.25);
      const hazardZ = Math.floor(vector.z * 1.25);
      const position = {
        x: 0, y: 64, z: 0,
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
        entity: { position, yaw },
        blockAt(point) {
          if (
            Math.floor(point.x) === hazardX &&
            Math.floor(point.z) === hazardZ &&
            Math.floor(point.y) === 63
          ) {
            return { name: "magma_block", boundingBox: "block" };
          }
          return { name: "air", boundingBox: "empty" };
        }
      };

      const scan = scanNavigation(bot);
      assert.equal(
        scan.paths[expectedDirection].status,
        "lava",
        `yaw ${yaw}: expected hazard in ${expectedDirection}`
      );
      for (const direction of directionNames) {
        if (direction !== expectedDirection) {
          assert.notEqual(
            scan.paths[direction].status,
            "lava",
            `yaw ${yaw}: hazard incorrectly reported in ${direction}`
          );
        }
      }
    }
  }
});

test("classifies damaging terrain as a hazard instead of a clear path", () => {
  for (const hazardName of [
    "fire",
    "soul_fire",
    "campfire",
    "soul_campfire",
    "magma_block",
    "cactus",
    "sweet_berry_bush",
    "powder_snow",
    "wither_rose"
  ]) {
    const position = {
      x: 0, y: 64, z: 0,
      offset(dx, dy, dz) {
        return { x: this.x + dx, y: this.y + dy, z: this.z + dz, offset: this.offset };
      }
    };
    const bot = {
      entity: { position, yaw: 0 },
      blockAt(point) {
        if (
          Math.floor(point.x) === 0 &&
          Math.floor(point.z) === -2 &&
          Math.floor(point.y) === 63
        ) {
          return { name: hazardName, boundingBox: "block" };
        }
        return { name: "air", boundingBox: "empty" };
      }
    };

    const scan = scanNavigation(bot);
    assert.equal(scan.paths.forward.status, "lava", hazardName);
  }
});
