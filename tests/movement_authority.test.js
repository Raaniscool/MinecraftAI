"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createMovementAuthority, DEFAULT_PRIORITIES } = require("../src/movement_authority");

test("only the current movement lease can release its ownership", () => {
  const authority = createMovementAuthority();
  const policy = authority.acquire("neural_policy");
  const pathfinder = authority.acquire("pathfinder");

  assert.ok(policy);
  assert.ok(pathfinder);
  assert.equal(authority.owns("pathfinder"), true);
  assert.equal(authority.release(policy, "stale_timer"), false);
  assert.equal(authority.owns("pathfinder"), true);
  assert.equal(authority.release(pathfinder, "explicit_route_finished"), true);
  assert.equal(authority.snapshot(), null);
});

test("safety override is not an authorized movement controller", () => {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });

  const policy = authority.acquire("neural_policy");
  const override = authority.acquire("safety_override", { reason: "urgent_threat" });

  assert.ok(policy);
  assert.equal(override, null);
  assert.equal(authority.owns("neural_policy"), true);
  assert.equal(events.some(event =>
    event.name === "movement_control_rejected" &&
    event.details.reason === "controller_not_authorized"
  ), true);
  assert.equal(Object.hasOwn(DEFAULT_PRIORITIES, "safety_override"), false);
});

test("a higher priority explicit path executor can preempt policy movement", () => {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });

  authority.acquire("neural_policy");
  const path = authority.acquire("pathfinder", { reason: "explicit_user_destination" });
  assert.equal(authority.owns("pathfinder"), true);
  assert.equal(events.some(event => event.name === "movement_control_preempted"), true);
  assert.ok(path);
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

test("the policy can take control after the explicit route releases its lease", () => {
  const authority = createMovementAuthority();
  const pathfinder = authority.acquire("pathfinder");
  assert.ok(pathfinder);

  assert.equal(authority.release(pathfinder, "explicit_destination_finished"), true);
  const policy = authority.acquire("neural_policy", { action: "forward" });
  assert.ok(policy);
  assert.equal(authority.owns("neural_policy"), true);
});

test("caller details cannot overwrite the authoritative rejection reason", () => {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });

  const pathfinder = authority.acquire("pathfinder");
  const denied = authority.acquire("neural_policy", {
    reason: "requested_by_test",
    request_id: "movement-test"
  });

  assert.ok(pathfinder);
  assert.equal(denied, null);
  const rejection = events.find(event => event.name === "movement_control_rejected");
  assert.equal(rejection.details.reason, "higher_priority_controller_active");
  assert.equal(rejection.details.request_id, "movement-test");
});

test("telemetry failures cannot strand or interrupt movement ownership", () => {
  const authority = createMovementAuthority({
    recordEvent() { throw new Error("simulated telemetry failure"); }
  });

  const lease = authority.acquire("neural_policy");
  assert.ok(lease);
  assert.equal(authority.snapshot().token, lease.token);
  assert.equal(authority.owns("neural_policy"), true);

  assert.equal(authority.release(lease, "finished"), true);
  assert.equal(authority.snapshot(), null);
  assert.equal(authority.release(lease, "duplicate_release"), false);
});

test("telemetry failures cannot interrupt a rejected ownership request", () => {
  const authority = createMovementAuthority({
    recordEvent() { throw new Error("simulated telemetry failure"); }
  });
  const lease = authority.acquire("pathfinder");
  assert.ok(lease);

  assert.equal(authority.acquire("neural_policy"), null);
  assert.equal(authority.snapshot().token, lease.token);
  assert.equal(authority.acquire("safety_override"), null);
});

