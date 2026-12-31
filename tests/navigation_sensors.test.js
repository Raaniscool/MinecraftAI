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
  const headings = [
    {
      yaw: 0,
      vectors: {
        forward: { x: 0, z: -1 },
        left: { x: -1, z: 0 },
        right: { x: 1, z: 0 },
        back: { x: 0, z: 1 }
      }
    },
    {
      yaw: Math.PI / 2,
      vectors: {
        forward: { x: -1, z: 0 },
        left: { x: 0, z: 1 },
        right: { x: 0, z: -1 },
        back: { x: 1, z: 0 }
      }
    },
    {
      yaw: Math.PI,
      vectors: {
        forward: { x: 0, z: 1 },
        left: { x: 1, z: 0 },
        right: { x: -1, z: 0 },
        back: { x: 0, z: -1 }
      }
    },
    {
      yaw: Math.PI * 1.5,
      vectors: {
        forward: { x: 1, z: 0 },
        left: { x: 0, z: -1 },
        right: { x: 0, z: 1 },
        back: { x: -1, z: 0 }
      }
    }
  ];
  const directionNames = ["forward", "left", "right", "back"];

  for (const { yaw, vectors } of headings) {
    for (const expectedDirection of directionNames) {
      const vector = vectors[expectedDirection];
      const expectedX = vector.x * 1.25;
      const expectedZ = vector.z * 1.25;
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
            Math.abs(point.x - expectedX) < 0.01 &&
            Math.abs(point.z - expectedZ) < 0.01 &&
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
