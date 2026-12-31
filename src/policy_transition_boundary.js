"use strict";

function createPolicyTransitionBoundary(recordEvent) {
  if (typeof recordEvent !== "function") {
    throw new TypeError("recordEvent must be a function.");
  }

  let pendingObservationSequence = null;

  return {
    notePolicyDecision(sequence) {
      if (Number.isInteger(sequence) && sequence > 0) {
        pendingObservationSequence = sequence;
      }
    },

    interrupt(details = {}) {
      if (pendingObservationSequence === null) return false;
      const sequence = pendingObservationSequence;
      try {
        recordEvent("control_override", {
          ...(details && typeof details === "object" ? details : {}),
          observation_sequence: sequence,
        });
      } catch {
        return false;
      }
      pendingObservationSequence = null;
      return true;
    },

    get pendingObservationSequence() {
      return pendingObservationSequence;
    },
  };
}

module.exports = { createPolicyTransitionBoundary };
