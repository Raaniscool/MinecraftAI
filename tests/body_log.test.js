"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { formatBodyLog } = require("../src/body_log");

test("suppresses high-volume telemetry in normal PowerShell output", () => {
  assert.equal(formatBodyLog("inventory_snapshot", { slots: Array(46).fill(null) }), "");
  assert.equal(formatBodyLog("entity_entered_range", { entity: { name: "zombie" } }), "");
  assert.equal(formatBodyLog("neural_action_attempted", { action_name: "forward" }), "");
});

test("prints an important attack as one compact line", () => {
  const line = formatBodyLog("entity_attack_started", {
    target_id: 42,
    target_name: "zombie",
    distance: 2.345,
    observation_sequence: 7773,
    nearby_entities: Array(20).fill({ name: "zombie" })
  });

  assert.match(line, /^\[\d{2}:\d{2}:\d{2}\] BODY ATTACK zombie 2\.3m$/);
  assert.doesNotMatch(line, /observation_sequence|nearby_entities|target_id/);
  assert.equal(line.includes("\n"), false);
  assert.ok(line.length < 64);
});

test("summarizes explicit damage sources", () => {
  const line = formatBodyLog("damage_taken", {
    source_name: "zombie",
    source_type: "mob",
    source_type_id: 54
  });
  assert.match(line, /^\\[\\d{2}:\\d{2}:\\d{2}\\] BODY HIT BY zombie$/);
  assert.ok(line.length < 56);
});

test("summarizes health, food, and status-effect changes", () => {
  assert.match(
    formatBodyLog("health_decreased", { previous: 20, current: 14 }),
    /HP 20→14/
  );
  assert.match(
    formatBodyLog("hunger_decreased", { previous: 20, current: 16 }),
    /FOOD 20→16/
  );
  assert.match(
    formatBodyLog("status_effect_applied", {
      effect_name: "hunger", amplifier: 0, duration: 180
    }),
    /EFFECT \+hunger L1/
  );
});

test("keeps errors and deaths visually distinct", () => {
  assert.match(
    formatBodyLog("adapter_error", { message: "socket closed" }),
    /^\[\d{2}:\d{2}:\d{2}\] ERROR socket closed$/
  );
  assert.match(
    formatBodyLog("death", {}),
    /^\[\d{2}:\d{2}:\d{2}\] WARN DEATH$/
  );
});

test("verbose mode exposes normally suppressed telemetry and details", () => {
  const line = formatBodyLog(
    "inventory_snapshot",
    { slots: [] },
    { verbose: true }
  );
  assert.match(line, /inventory_snapshot/);
  assert.match(line, /slots=\[\]/);
});
