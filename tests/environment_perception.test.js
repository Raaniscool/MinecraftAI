"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { readFluidEnvironment } = require("../src/environment_perception");

function makeBot(fluidPositions = new Map(), entityProperties = {}) {
  const position = {
    x: 0,
    y: 64,
    z: 0,
    offset(dx, dy, dz) {
      return {
        x: this.x + dx,
        y: this.y + dy,
        z: this.z + dz
      };
    }
  };
  return {
    entity: { position, ...entityProperties },
    blockAt(point) {
      const key = [Math.round(point.x), Math.round(point.y * 100) / 100,
        Math.round(point.z)].join(",");
      const kind = fluidPositions.get(key) || "air";
      return { name: kind };
    }
  };
}

test("reports body water, eye submersion, and nearby water separately", () => {
  const water = new Map([
    ["0,64.1,0", "water"],
    ["0,64.9,0", "water"],
    ["0,65.62,0", "water"],
    ["1,64.1,0", "water"]
  ]);
  const result = readFluidEnvironment(makeBot(water));

  assert.equal(result.is_in_water, true);
  assert.equal(result.is_underwater, true);
  assert.equal(result.nearby_water_fraction > 0, true);
  assert.equal(result.is_in_lava, false);
  assert.equal(result.eyes_in_lava, false);
  assert.equal(result.fluid_sample_coverage, 1);
});

test("distinguishes nearby water from being submerged", () => {
  const water = new Map([["1,64.1,0", "water"]]);
  const result = readFluidEnvironment(makeBot(water));

  assert.equal(result.is_in_water, false);
  assert.equal(result.is_underwater, false);
  assert.equal(result.nearby_water_fraction > 0, true);
});

test("reports lava observations without converting them into behavior rules", () => {
  const lava = new Map([
    ["0,64.1,0", "lava"],
    ["0,64.9,0", "lava"],
    ["0,65.62,0", "lava"]
  ]);
  const result = readFluidEnvironment(makeBot(lava));

  assert.equal(result.is_in_lava, true);
  assert.equal(result.eyes_in_lava, true);
  assert.equal(result.nearby_lava_fraction > 0, true);
});

test("uses Mineflayer's explicit in-water flag when available", () => {
  const water = new Map([["0,64.1,0", "water"]]);
  const result = readFluidEnvironment(makeBot(water, { isInWater: false }));

  assert.equal(result.is_in_water, false);
  assert.equal(result.is_underwater, false);
});

test("reports unavailable samples instead of claiming the body is dry", () => {
  const result = readFluidEnvironment({ entity: { position: { x: 0, y: 64, z: 0 } } });

  assert.equal(result.is_in_water, null);
  assert.equal(result.is_underwater, null);
  assert.equal(result.fluid_sample_coverage, 0);
});
