"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { formatBodyLog } = require("../src/body_log");

test("suppresses high-volume telemetry events in normal mode", () => {
  assert.equal(formatBodyLog("inventory_snapshot", { slots: Array(46).fill(null) }), "");
  assert.equal(formatBodyLog("entity_entered_range", { entity: { name: "zombie" } }), "");
  assert.equal(formatBodyLog("neural_action_attempted", { action_name: "forward" }), "");
});

test("prints important gameplay events as a compact single line", () => {
  const line = formatBodyLog("entity_attack_started", {
    target_id: 42,
    target_name: "zombie",
    distance: 2.345,
    observation_sequence: 7773,
    nearby_entities: Array(20).fill({ name: "zombie" })
  });

  assert.match(line, /^\[BODY \d{2}:\d{2}:\d{2}\] entity_attack_started/);
  assert.match(line, /target_name=zombie/);
  assert.match(line, /target_id=42/);
  assert.doesNotMatch(line, /observation_sequence|nearby_entities/);
  assert.equal(line.includes("\n"), false);
});

test("keeps errors visible and marks them clearly", () => {
  const line = formatBodyLog("adapter_error", { message: "socket closed" });
  assert.match(line, /^\[ERROR /);
  assert.match(line, /message=socket closed/);
});

test("verbose mode exposes normally suppressed telemetry", () => {
  const line = formatBodyLog("inventory_snapshot", { slots: [] }, { verbose: true });
  assert.match(line, /inventory_snapshot/);
});
