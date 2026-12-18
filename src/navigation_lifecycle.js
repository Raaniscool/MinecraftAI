"use strict";

function canResumeNavigationAfterAction({
  userPaused = false,
  shuttingDown = false,
  botReady = false,
  health,
  windowOpen = false,
  manualCommandActive = false
} = {}) {
  const currentHealth = Number(health);
  return (
    userPaused !== true &&
    shuttingDown !== true &&
    botReady === true &&
    Number.isFinite(currentHealth) &&
    currentHealth > 0 &&
    windowOpen !== true &&
    manualCommandActive !== true
  );
}

function shouldSendPolicyObservation(
  worldActionBusy,
  userPaused = false,
  manualCommandActive = false
) {
  return (
    worldActionBusy !== true &&
    userPaused !== true &&
    manualCommandActive !== true
  );
}

function isBotAlive(health) {
  return !(Number.isFinite(health) && health <= 0);
}

module.exports = { canResumeNavigationAfterAction, isBotAlive, shouldSendPolicyObservation };
