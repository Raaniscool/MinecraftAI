"use strict";

function recordCommandFailure(command, kind, targetKey, maxAttempts = 3) {
  if (!command || typeof command !== "object") {
    return { attempts: 0, maxAttempts, exhausted: true };
  }
  const key = String(targetKey ?? "");
  const limit = Number.isFinite(Number(maxAttempts))
    ? Math.max(1, Math.min(20, Math.floor(Number(maxAttempts))))
    : 3;
  const failures = command._retryFailures && typeof command._retryFailures === "object"
    ? command._retryFailures
    : {};
  const previous = failures[kind];
  const attempts = previous && previous.targetKey === key
    ? Math.max(0, Number(previous.attempts) || 0) + 1
    : 1;
  command._retryFailures = {
    ...failures,
    [kind]: { targetKey: key, attempts }
  };
  return { attempts, maxAttempts: limit, exhausted: attempts >= limit };
}

function clearCommandFailure(command, kind) {
  if (!command || typeof command !== "object" ||
      !command._retryFailures || typeof command._retryFailures !== "object") {
    return false;
  }
  if (!Object.prototype.hasOwnProperty.call(command._retryFailures, kind)) return false;
  const next = { ...command._retryFailures };
  delete next[kind];
  command._retryFailures = next;
  if (Object.keys(next).length === 0) delete command._retryFailures;
  return true;
}

module.exports = { recordCommandFailure, clearCommandFailure };
