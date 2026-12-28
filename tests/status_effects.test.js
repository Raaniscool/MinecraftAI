"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  normalizeStatusEffect,
  readStatusEffects
} = require("../src/status_effects");

const registry = {
  effectsById: {
    17: { id: 17, name: "hunger" },
    18: { id: 18, name: "weakness" }
  }
};

test("reads active effects from Mineflayer's id-keyed effect map", () => {
  const effects = readStatusEffects({
    effects: {
      17: { amplifier: 0, duration: 180 },
      18: { id: 18, amplifier: 1, duration: 80 }
    }
  }, registry);

  assert.deepEqual(effects, [
    { id: 17, name: "hunger", amplifier: 0, duration: 180 },
    { id: 18, name: "weakness", amplifier: 1, duration: 80 }
  ]);
});

test("supports Map and array effect collections", () => {
  assert.deepEqual(
    readStatusEffects({
      effects: new Map([[17, { amplifier: 0, duration: 10 }]])
    }, registry),
    [{ id: 17, name: "hunger", amplifier: 0, duration: 10 }]
  );
  assert.deepEqual(
    readStatusEffects({
      effects: [{ id: 18, amplifier: 2, duration: 5 }]
    }, registry),
    [{ id: 18, name: "weakness", amplifier: 2, duration: 5 }]
  );
});

test("rejects malformed effects and uses a stable id fallback name", () => {
  assert.equal(normalizeStatusEffect(null, registry), null);
  assert.equal(normalizeStatusEffect({ amplifier: 0 }, registry), null);
  assert.deepEqual(
    normalizeStatusEffect({ id: 999, amplifier: -1, duration: -2 }, registry),
    { id: 999, name: "effect_999", amplifier: 0, duration: null }
  );
});
