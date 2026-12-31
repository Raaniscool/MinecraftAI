"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createPolicyTransitionBoundary } = require("../src/policy_transition_boundary");

test("manual interruption marks the currently pending policy observation", () => {
  const events = [];
  const boundary = createPolicyTransitionBoundary((name, details) => {
    events.push({ name, details });
  });

  boundary.notePolicyDecision(41);
  assert.equal(boundary.interrupt({
    controller: "manual_user_command",
    reason: "manual_command_started",
    command_type: "gather",
  }), true);

  assert.deepEqual(events, [{
    name: "control_override",
    details: {
      controller: "manual_user_command",
      reason: "manual_command_started",
      command_type: "gather",
      observation_sequence: 41,
    },
  }]);
  assert.equal(boundary.pendingObservationSequence, null);
});

test("a transition boundary is emitted at most once", () => {
  const events = [];
  const boundary = createPolicyTransitionBoundary((name, details) => {
    events.push({ name, details });
  });

  boundary.notePolicyDecision(7);
  assert.equal(boundary.interrupt({ reason: "pause" }), true);
  assert.equal(boundary.interrupt({ reason: "duplicate" }), false);
  assert.equal(events.length, 1);
});

test("a newer policy decision replaces the older pending sequence", () => {
  const events = [];
  const boundary = createPolicyTransitionBoundary((name, details) => {
    events.push({ name, details });
  });

  boundary.notePolicyDecision(10);
  boundary.notePolicyDecision(11);
  assert.equal(boundary.interrupt({ controller: "user_pause", reason: "paused" }), true);
  assert.equal(events[0].details.observation_sequence, 11);
});
