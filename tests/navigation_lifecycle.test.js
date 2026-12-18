"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  canResumeNavigationAfterAction
} = require("../src/navigation_lifecycle");

test("navigation resumes only for a ready, living, unpaused bot", () => {
  assert.equal(canResumeNavigationAfterAction({
    botReady: true,
    health: 20
  }), true);
});

test("an in-flight action cannot restart navigation after user pause", () => {
  assert.equal(canResumeNavigationAfterAction({
    userPaused: true,
    botReady: true,
    health: 20
  }), false);
});

test("action cleanup does not override an active manual gather or food command", () => {
  assert.equal(canResumeNavigationAfterAction({
    botReady: true,
    health: 20,
    manualCommandActive: true
  }), false);
});

test("navigation does not resume during shutdown, after death, or with a window open", () => {
  const base = { botReady: true, health: 20 };
  assert.equal(canResumeNavigationAfterAction({ ...base, shuttingDown: true }), false);
  assert.equal(canResumeNavigationAfterAction({ ...base, health: 0 }), false);
  assert.equal(canResumeNavigationAfterAction({ ...base, windowOpen: true }), false);
  assert.equal(canResumeNavigationAfterAction({ ...base, health: NaN }), false);
});
