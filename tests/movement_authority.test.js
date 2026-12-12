"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createMovementAuthority } = require("../src/movement_authority");

test("only the current movement lease can release its ownership", () => {
  const authority = createMovementAuthority();
  const policy = authority.acquire("neural_policy");
  const safety = authority.acquire("safety_override");

  assert.ok(policy);
  assert.ok(safety);
  assert.equal(authority.owns("safety_override"), true);
  assert.equal(authority.release(policy, "stale_timer"), false);
  assert.equal(authority.owns("safety_override"), true);
  assert.equal(authority.release(safety, "action_finished"), true);
  assert.equal(authority.snapshot(), null);
});

test("higher priority safety controller can preempt ordinary policy movement", () => {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });

  authority.acquire("neural_policy");
  const emergency = authority.acquire("safety_override", { reason: "urgent_threat" });
  assert.equal(authority.owns("safety_override"), true);
  assert.equal(events.some(event => event.name === "movement_control_preempted"), true);
  assert.ok(emergency);
});

test("lower priority policy cannot take control away from pathfinding", () => {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });

  authority.acquire("pathfinder");
  assert.equal(authority.acquire("neural_policy"), null);
  assert.equal(authority.owns("pathfinder"), true);
  assert.equal(events.some(event =>
    event.name === "movement_control_rejected" &&
    event.details.reason === "higher_priority_controller_active"
  ), true);
});

test("same controller can refresh its lease without competing with itself", () => {
  const authority = createMovementAuthority();
  const first = authority.acquire("neural_policy");
  const second = authority.acquire("neural_policy");

  assert.notEqual(first.token, second.token);
  assert.equal(authority.owns("neural_policy"), true);
  assert.equal(authority.release(first), false);
  assert.equal(authority.release(second), true);
});

test("an explicit policy movement request can take over after pathfinder releases its lease", () => {
  const authority = createMovementAuthority();
  const pathfinder = authority.acquire("pathfinder");
  assert.ok(pathfinder);
  assert.equal(authority.owns("pathfinder"), true);

  assert.equal(authority.release(pathfinder, "policy_selected_direct_movement"), true);
  const policy = authority.acquire("neural_policy", { action: "forward" });
  assert.ok(policy);
  assert.equal(authority.owns("neural_policy"), true);
});
