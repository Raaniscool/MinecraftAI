"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createPolicyMovementFeedback } = require("../src/policy_movement_feedback");

test("reports repeated horizontal non-progress without changing the action", () => {
  const events = [];
  const feedback = createPolicyMovementFeedback({ recordEvent(name, details) { events.push({ name, details }); } });
  feedback.beginAction("forward_jump", { x: 1, y: 64, z: 1 });
  feedback.observe({ x: 1, y: 65, z: 1 });
  feedback.observe({ x: 1, y: 64, z: 1 });
  const result = feedback.observe({ x: 1, y: 65, z: 1 });
  assert.equal(result.stalled, true);
  assert.equal(events.filter(event => event.name === "policy_movement_stalled").length, 1);
  assert.equal(events[0].details.action_name, "forward_jump");
});

test("reports recovery after horizontal progress resumes", () => {
  const events = [];
  const feedback = createPolicyMovementFeedback({ recordEvent(name, details) { events.push({ name, details }); } });
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0.5, y: 64, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_recovered"), true);
});

test("does not treat vertical jumping as horizontal progress", () => {
  const events = [];
  const feedback = createPolicyMovementFeedback({ recordEvent(name, details) { events.push({ name, details }); } });
  feedback.beginAction("forward_jump", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_stalled"), true);
});

test("ignores non-translation actions and resets cleanly between actions", () => {
  const events = [];
  const feedback = createPolicyMovementFeedback({ recordEvent(name, details) { events.push({ name, details }); } });
  feedback.beginAction("idle", { x: 0, y: 64, z: 0 });
  assert.equal(feedback.observe({ x: 0, y: 64, z: 0 }).checked, false);
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("test_reset");
  feedback.beginAction("strafe_left", { x: 0, y: 64, z: 0 });
  assert.equal(feedback.observe({ x: 0, y: 64, z: 0 }).consecutive_no_progress_samples, 1);
  assert.equal(events.some(event => event.name === "policy_movement_action_ended"), true);
});
