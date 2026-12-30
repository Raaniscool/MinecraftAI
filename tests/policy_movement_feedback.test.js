"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createPolicyMovementFeedback } = require("../src/policy_movement_feedback");

function createHarness() {
  const events = [];
  let now = 1000;
  const feedback = createPolicyMovementFeedback({
    clock: () => now,
    recordEvent(name, details) { events.push({ name, details }); }
  });
  return { feedback, events, advance(ms) { now += ms; } };
}

test("reports repeated horizontal non-progress without changing the action", () => {
  const { feedback, events } = createHarness();
  feedback.beginAction("forward_jump", { x: 1, y: 64, z: 1 }, 5);
  feedback.observe({ x: 1, y: 65, z: 1 });
  feedback.observe({ x: 1, y: 64, z: 1 });
  const result = feedback.observe({ x: 1, y: 65, z: 1 });
  assert.equal(result.stalled, true);
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(events[0].details.action_name, "forward_jump");
  assert.equal(events[0].details.observation_sequence, 5);
});

test("carries a stall streak across repeated short forward actions", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 }, 7);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 }, 8);
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 }, 9);
  const result = feedback.observe({ x: 0, y: 65, z: 0 });

  assert.equal(result.stalled, true);
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(stalls[0].details.observation_sequence, 9);
});

test("samples position briefly after the movement controls are cleared", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 }, 12);
  feedback.endAction("controls_cleared");
  advance(1000);
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(stalls[0].details.observation_sequence, 12);
});

test("reports recovery after the policy selects a different direction", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 }, 14);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("strafe_left", { x: 0, y: 64, z: 0 }, 15);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0.5, y: 64, z: 0 });

  const recovered = events.find(event => event.name === "policy_movement_recovered");
  assert.ok(recovered);
  assert.equal(recovered.details.observation_sequence, 15);
  assert.equal(recovered.details.movement_group, "left");
});

test("preserves recovery context across a brief look action", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 }, 22);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");

  advance(300);
  feedback.beginAction("look_left", { x: 0, y: 64, z: 0 }, 23);
  feedback.endAction("controls_cleared");

  advance(300);
  feedback.beginAction("strafe_right", { x: 0, y: 64, z: 0 }, 24);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0.5 });

  const recovered = events.find(event => event.name === "policy_movement_recovered");
  assert.ok(recovered);
  assert.equal(recovered.details.observation_sequence, 24);
  assert.equal(recovered.details.movement_group, "right");
});

test("reports recovery after horizontal progress resumes", () => {
  const { feedback, events } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0.5, y: 64, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_recovered"), true);
});

test("does not treat vertical jumping as horizontal progress", () => {
  const { feedback, events } = createHarness();
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_stalled"), true);
});

test("resets after death or a changed movement direction", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");
  feedback.endAction("death");

  advance(100);
  feedback.beginAction("strafe_left", { x: 0, y: 64, z: 0 });
  const result = feedback.observe({ x: 0, y: 64, z: 0 });
  assert.equal(result.consecutive_no_progress_samples, 1);
  assert.equal(feedback.observe({ x: 0, y: 64, z: 0 }).consecutive_no_progress_samples, 2);
});

test("expires a previous movement streak after a long idle gap", () => {
  const { feedback, advance } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");
  advance(3000);
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  const result = feedback.observe({ x: 0, y: 64, z: 0 });
  assert.equal(result.consecutive_no_progress_samples, 1);
});
