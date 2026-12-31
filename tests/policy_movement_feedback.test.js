"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  MOVEMENT_GROUPS,
  createPolicyMovementFeedback
} = require("../src/policy_movement_feedback");

function createHarness(startAt = 0, recordEvent) {
  const events = [];
  let now = startAt;
  const feedback = createPolicyMovementFeedback({
    clock: () => now,
    recordEvent(name, details) {
      events.push({ name, details });
      if (recordEvent) recordEvent(name, details);
    }
  });
  return { feedback, events, advance(ms) { now += ms; } };
}

test("covers every horizontal action in the current 37-action vocabulary", () => {
  assert.deepEqual(MOVEMENT_GROUPS, {
    forward: "forward",
    forward_jump: "forward",
    sneak_forward: "forward",
    sprint_forward: "forward",
    sprint_jump: "forward",
    backward: "backward",
    backward_jump: "backward",
    sneak_backward: "backward",
    strafe_left: "left",
    sneak_left: "left",
    strafe_right: "right",
    sneak_right: "right",
    sprint_left: "forward_left",
    sprint_right: "forward_right"
  });
});

test("detects sprint-jumping into a wall and attributes the active observation", () => {
  const { feedback, events } = createHarness();
  feedback.beginAction("sprint_jump", { x: 1, y: 64, z: 1 }, 5);
  feedback.observe({ x: 1, y: 65, z: 1 });
  feedback.observe({ x: 1, y: 64, z: 1 });
  const result = feedback.observe({ x: 1, y: 65, z: 1 });

  assert.equal(result.stalled, true);
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(stalls[0].details.action_name, "sprint_jump");
  assert.equal(stalls[0].details.movement_group, "forward");
  assert.equal(stalls[0].details.observation_sequence, 5);
});

test("carries a no-progress streak across repeated short actions in the same group", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 }, 7);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("sprint_forward", { x: 0, y: 64, z: 0 }, 8);
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 9);
  const result = feedback.observe({ x: 0, y: 65, z: 0 });

  assert.equal(result.stalled, true);
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(stalls[0].details.observation_sequence, 9);
});

test("samples briefly after controls clear and keeps the current action sequence", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 12);
  feedback.endAction("controls_cleared");
  advance(1000);
  feedback.observe({ x: 0, y: 65, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 65, z: 0 });
  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.equal(stalls.length, 1);
  assert.equal(stalls[0].details.observation_sequence, 12);
});

test("reports recovery when a different selected direction makes progress", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 14);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("sprint_left", { x: 0, y: 64, z: 0 }, 15);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0.5, y: 64, z: 0 });

  const recovered = events.find(event => event.name === "policy_movement_recovered");
  assert.ok(recovered);
  assert.equal(recovered.details.observation_sequence, 15);
  assert.equal(recovered.details.movement_group, "forward_left");
});

test("preserves a short recovery watch across a look action", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 22);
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

test("does not flag pure jump, sneak, swim, idle, or look actions as horizontal stalls", () => {
  for (const action of ["jump", "sneak", "swim_up", "swim_down", "idle", "look_down"]) {
    const { feedback, events } = createHarness();
    feedback.beginAction(action, { x: 0, y: 64, z: 0 }, 30);
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.observe({ x: 0, y: 64, z: 0 });
    assert.equal(events.some(event => event.name === "policy_movement_stalled"), false, action);
  }
});

test("resets attribution on manual control, world action, death, and other handoffs", () => {
  for (const reason of ["manual_control_override", "policy_world_action", "death", "respawn", "adapter_disconnected", "shutdown"]) {
    const { feedback, events } = createHarness();
    feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 40);
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.endAction(reason);
    feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 41);
    feedback.observe({ x: 0, y: 64, z: 0 });
    assert.equal(events.some(event => event.name === "policy_movement_stalled"), false, reason);
  }
});

test("rejects malformed coordinates instead of coercing null or strings to zero", () => {
  const { feedback, events } = createHarness();
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 }, 50);
  assert.equal(feedback.observe({ x: null, y: 64, z: 0 }).reason, "position_unavailable");
  assert.equal(feedback.observe({ x: "0", y: 64, z: 0 }).reason, "position_unavailable");
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_stalled"), true);
});

test("telemetry exceptions cannot break movement observation", () => {
  const feedback = createPolicyMovementFeedback({
    recordEvent() { throw new Error("telemetry offline"); },
    clock: () => 1000
  });
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 }, 60);
  assert.doesNotThrow(() => {
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.observe({ x: 0, y: 64, z: 0 });
    feedback.observe({ x: 0, y: 64, z: 0 });
  });
});


test("repeats a stall signal for each new policy decision that persists in the same blocked direction", () => {
  const { feedback, events, advance } = createHarness();
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 81);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  assert.equal(feedback.observe({ x: 0, y: 64, z: 0 }).stalled, true);
  feedback.endAction("controls_cleared");

  advance(1000);
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 82);
  assert.equal(feedback.observe({ x: 0, y: 64, z: 0 }).stalled, true);

  const stalls = events.filter(event => event.name === "policy_movement_stalled");
  assert.deepEqual(stalls.map(event => event.details.observation_sequence), [81, 82]);
});

test("the continuity timer works when its clock starts at zero", () => {
  const { feedback, advance, events } = createHarness(0);
  feedback.beginAction("forward", { x: 0, y: 64, z: 0 }, 70);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.endAction("controls_cleared");
  advance(1000);
  feedback.beginAction("sprint_jump", { x: 0, y: 64, z: 0 }, 71);
  feedback.observe({ x: 0, y: 64, z: 0 });
  feedback.observe({ x: 0, y: 64, z: 0 });
  assert.equal(events.some(event => event.name === "policy_movement_stalled"), true);
});
