"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { executePolicyLookAction, lookTarget } = require("../src/policy_look_action");

test("maps all four look actions to bounded yaw and pitch targets", () => {
  const entity = { yaw: 0.5, pitch: Math.PI / 2 - 0.1 };
  assert.deepEqual(lookTarget(entity, "look_left"), { yaw: 0.15, pitch: Math.PI / 2 - 0.1 });
  assert.deepEqual(lookTarget(entity, "look_right"), { yaw: 0.85, pitch: Math.PI / 2 - 0.1 });
  assert.deepEqual(lookTarget(entity, "look_up"), { yaw: 0.5, pitch: Math.PI / 2 });
  assert.deepEqual(lookTarget(entity, "look_down"), { yaw: 0.5, pitch: Math.PI / 2 - 0.35 });
});

test("records look action success only after Mineflayer look resolves", async () => {
  const events = [];
  let resolveLook;
  const bot = {
    entity: { yaw: 0, pitch: 0 },
    look() {
      return new Promise(resolve => { resolveLook = resolve; });
    }
  };
  const operation = executePolicyLookAction({
    bot,
    actionName: "look_left",
    observationSequence: 12,
    recordEvent(name, details) { events.push({ name, details }); }
  });

  await Promise.resolve();
  assert.equal(events.some(event => event.name === "action_applied"), false);
  resolveLook();
  const result = await operation;

  assert.equal(result.success, true);
  assert.equal(events.filter(event => event.name === "action_applied").length, 1);
  assert.equal(events.some(event => event.name === "neural_action_outcome"), false);
  assert.equal(events.at(-1).details.success, true);
  assert.equal(events.at(-1).details.observation_sequence, 12);
});

test("records a rejected look action as failure without contradictory success telemetry", async () => {
  const events = [];
  const bot = {
    entity: { yaw: 0, pitch: 0 },
    async look() { throw new Error("look_rejected"); }
  };
  const result = await executePolicyLookAction({
    bot,
    actionName: "look_up",
    observationSequence: 31,
    recordEvent(name, details) { events.push({ name, details }); }
  });

  assert.equal(result.success, false);
  assert.equal(result.reason, "look_action_failed");
  assert.equal(events.some(event => event.name === "action_applied"), false);
  assert.equal(events.filter(event => event.name === "neural_action_outcome").length, 1);
  assert.equal(events.at(-1).name, "action_failed");
  assert.equal(events.at(-1).details.reason, "look_action_failed");
  assert.equal(events.at(-1).details.observation_sequence, 31);
});

test("records synchronous look API errors as failures", async () => {
  const events = [];
  const result = await executePolicyLookAction({
    bot: { entity: { yaw: 0, pitch: 0 }, look() { throw new Error("sync_failure"); } },
    actionName: "look_right",
    observationSequence: 32,
    recordEvent(name, details) { events.push({ name, details }); }
  });
  assert.equal(result.success, false);
  assert.equal(events.some(event => event.name === "action_applied"), false);
  assert.equal(events.some(event => event.name === "neural_action_outcome"), true);
});
