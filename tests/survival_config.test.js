"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { isSurvivalFallbackEnabled } = require("../src/survival_config");

test("automatic eating fallback is disabled by default", () => {
  assert.equal(isSurvivalFallbackEnabled({}), false);
});

test("automatic eating fallback requires explicit true opt-in", () => {
  assert.equal(isSurvivalFallbackEnabled({ MINEBRAIN_SURVIVAL_FALLBACK: "true" }), true);
  assert.equal(isSurvivalFallbackEnabled({ MINEBRAIN_SURVIVAL_FALLBACK: "TRUE" }), true);
  assert.equal(isSurvivalFallbackEnabled({ MINEBRAIN_SURVIVAL_FALLBACK: "1" }), false);
  assert.equal(isSurvivalFallbackEnabled({ MINEBRAIN_SURVIVAL_FALLBACK: "false" }), false);
});

test("invalid environment input keeps the fallback disabled", () => {
  assert.equal(isSurvivalFallbackEnabled(null), false);
  assert.equal(isSurvivalFallbackEnabled("true"), false);
});
