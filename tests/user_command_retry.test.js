"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { recordCommandFailure, clearCommandFailure } = require("../src/user_command_retry");

test("counts repeated failures for the same target and stops at the configured limit", () => {
  const command = {};
  assert.deepEqual(recordCommandFailure(command, "action", "oak_log", 3), {
    attempts: 1, maxAttempts: 3, exhausted: false
  });
  assert.equal(recordCommandFailure(command, "action", "oak_log", 3).exhausted, false);
  assert.deepEqual(recordCommandFailure(command, "action", "oak_log", 3), {
    attempts: 3, maxAttempts: 3, exhausted: true
  });
});

test("a different target starts a fresh failure streak", () => {
  const command = {};
  recordCommandFailure(command, "navigation", "oak_log@1,64,1", 2);
  assert.deepEqual(recordCommandFailure(command, "navigation", "birch_log@4,64,2", 2), {
    attempts: 1, maxAttempts: 2, exhausted: false
  });
});

test("failure streaks are independent and can be reset", () => {
  const command = {};
  recordCommandFailure(command, "action", "oak_log", 2);
  recordCommandFailure(command, "navigation", "oak_log", 2);
  assert.equal(clearCommandFailure(command, "action"), true);
  assert.equal(recordCommandFailure(command, "action", "oak_log", 2).attempts, 1);
  assert.equal(recordCommandFailure(command, "navigation", "oak_log", 2).attempts, 2);
});

test("invalid command inputs fail closed without throwing", () => {
  assert.deepEqual(recordCommandFailure(null, "action", "oak_log", 3), {
    attempts: 0, maxAttempts: 3, exhausted: true
  });
  assert.equal(clearCommandFailure(null, "action"), false);
});
