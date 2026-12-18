"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  canResumeNavigationAfterAction,
  isBotAlive,
  shouldSendPolicyObservation
} = require("../src/navigation_lifecycle");

test("world sensing may continue while policy observations pause for busy, paused, or manual states", () => {
  assert.equal(shouldSendPolicyObservation(false), true);
  assert.equal(shouldSendPolicyObservation(true), false);
  assert.equal(shouldSendPolicyObservation(false, true), false);
  assert.equal(shouldSendPolicyObservation(false, false, true), false);
});

test("dead health values are never treated as an alive player", () => {
  assert.equal(isBotAlive(20), true);
  assert.equal(isBotAlive(0), false);
  assert.equal(isBotAlive(-1), false);
  assert.equal(isBotAlive(NaN), true);
  assert.equal(isBotAlive(undefined), true);
});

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
