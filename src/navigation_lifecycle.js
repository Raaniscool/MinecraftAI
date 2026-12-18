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

module.exports = { canResumeNavigationAfterAction };
