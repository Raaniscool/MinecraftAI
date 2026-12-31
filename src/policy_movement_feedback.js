"use strict";

const DEFAULT_STUCK_SAMPLES = 3;
const DEFAULT_PROGRESS_EPSILON = 0.18;
const DEFAULT_ACTION_CONTINUITY_MS = 2500;

// Groups describe the horizontal direction expected from each policy action.
// Purely vertical and camera/idle actions are intentionally excluded.
const MOVEMENT_GROUPS = Object.freeze({
  forward: "forward",
  forward_jump: "forward",
  sneak_forward: "forward",
  sprint_forward: "forward",
  sprint_jump: "forward",
  backward: "backward",
  backward_jump: "backward",
  sneak_backward: "backward",
  strafe_left: "left",
  sneak_left: "left",
  strafe_right: "right",
  sneak_right: "right",
  sprint_left: "forward_left",
  sprint_right: "forward_right"
});
const MOVEMENT_ACTIONS = new Set(Object.keys(MOVEMENT_GROUPS));

function createPolicyMovementFeedback(options = {}) {
  const recordEvent = typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const clock = typeof options.clock === "function" ? options.clock : Date.now;
  const stuckSamples = Number.isFinite(Number(options.stuckSamples))
    ? Math.max(2, Math.min(10, Math.floor(Number(options.stuckSamples))))
    : DEFAULT_STUCK_SAMPLES;
  const progressEpsilon = Number.isFinite(Number(options.progressEpsilon))
    ? Math.max(0.05, Math.min(1, Number(options.progressEpsilon)))
    : DEFAULT_PROGRESS_EPSILON;
  const continuityMs = Number.isFinite(Number(options.continuityMs))
    ? Math.max(250, Math.min(10000, Number(options.continuityMs)))
    : DEFAULT_ACTION_CONTINUITY_MS;

  let actionName = null;
  let movementGroup = null;
  let observationSequence = null;
  let lastPosition = null;
  let noProgressSamples = 0;
  let lastStallReported = false;
  let lastStallEventSequence = null;
  let awaitingRecovery = false;
  let actionActive = false;
  let lastActionEndedAt = null;

  function readPosition(position) {
    if (!position || typeof position !== "object") return null;
    const { x, y, z } = position;
    if (
      typeof x !== "number" || !Number.isFinite(x) ||
      typeof y !== "number" || !Number.isFinite(y) ||
      typeof z !== "number" || !Number.isFinite(z)
    ) return null;
    return { x, y, z };
  }

  function emitEvent(name, details) {
    try {
      recordEvent(name, details);
    } catch (error) {
      // Telemetry must never break the body observation or movement loop.
      console.warn("[MINEBRAIN] Movement-feedback telemetry failed:",
        error && error.message ? error.message : String(error));
    }
  }

  function reset() {
    actionName = null;
    movementGroup = null;
    observationSequence = null;
    lastPosition = null;
    noProgressSamples = 0;
    lastStallReported = false;
    lastStallEventSequence = null;
    awaitingRecovery = false;
    actionActive = false;
    lastActionEndedAt = null;
  }

  function beginAction(name, position, sequence = null) {
    const nextName = MOVEMENT_ACTIONS.has(name) ? name : null;
    const nextGroup = nextName ? MOVEMENT_GROUPS[nextName] : null;
    const now = clock();
    const elapsed = lastActionEndedAt === null ? Infinity : now - lastActionEndedAt;
    const withinContinuity = elapsed >= 0 && elapsed <= continuityMs;
    const wasStalled = lastStallReported || awaitingRecovery;
    const canContinue = Boolean(nextGroup && nextGroup === movementGroup && withinContinuity);

    if (!canContinue) {
      noProgressSamples = 0;
      lastStallReported = false;
      lastStallEventSequence = null;
      awaitingRecovery = Boolean(wasStalled && withinContinuity);
      lastPosition = nextGroup ? readPosition(position) : null;
    }

    actionName = nextName;
    movementGroup = nextGroup;
    observationSequence = Number.isInteger(sequence) && sequence > 0 ? sequence : null;
    actionActive = Boolean(nextGroup);
    if (!nextGroup) {
      // A short look/idle/vertical action suspends horizontal sampling but
      // retains only the short recovery watch, never the old no-progress count.
      lastActionEndedAt = now;
      lastPosition = null;
    }
  }

  function observe(position) {
    const now = clock();
    if (!movementGroup) return { checked: false, reason: "no_active_movement_action" };
    if (!actionActive) {
      const elapsed = lastActionEndedAt === null ? Infinity : now - lastActionEndedAt;
      if (elapsed < 0 || elapsed > continuityMs) {
        reset();
        return { checked: false, reason: "movement_observation_window_expired" };
      }
    }

    const current = readPosition(position);
    if (!current) return { checked: false, reason: "position_unavailable" };
    if (!lastPosition) {
      lastPosition = current;
      return { checked: true, moved: false, reason: "baseline_created" };
    }

    // Vertical movement from jumping does not count as horizontal travel.
    const distance = Math.hypot(current.x - lastPosition.x, current.z - lastPosition.z);
    lastPosition = current;
    if (distance >= progressEpsilon) {
      const recovered = lastStallReported || awaitingRecovery;
      noProgressSamples = 0;
      lastStallReported = false;
      lastStallEventSequence = null;
      awaitingRecovery = false;
      if (recovered) {
        emitEvent("policy_movement_recovered", {
          action_name: actionName,
          movement_group: movementGroup,
          observation_sequence: observationSequence,
          distance_moved: Number(distance.toFixed(2))
        });
      }
      return { checked: true, moved: true, distance };
    }

    noProgressSamples += 1;
    if (
      noProgressSamples >= stuckSamples &&
      (!lastStallReported || observationSequence !== lastStallEventSequence)
    ) {
      lastStallReported = true;
      lastStallEventSequence = observationSequence;
      emitEvent("policy_movement_stalled", {
        action_name: actionName,
        movement_group: movementGroup,
        observation_sequence: observationSequence,
        consecutive_no_progress_samples: noProgressSamples,
        required_samples: stuckSamples,
        progress_epsilon: progressEpsilon,
        position: current,
        note: "Telemetry only. The neural policy remains responsible for choosing the next action."
      });
      return { checked: true, moved: false, stalled: true };
    }
    return {
      checked: true,
      moved: false,
      consecutive_no_progress_samples: noProgressSamples,
      stalled: lastStallReported
    };
  }

  function endAction(reason = "ended") {
    if (!actionActive) {
      if (reason !== "controls_cleared") reset();
      return;
    }

    const now = clock();
    emitEvent("policy_movement_action_ended", {
      action_name: actionName,
      movement_group: movementGroup,
      observation_sequence: observationSequence,
      reason,
      no_progress_samples: noProgressSamples,
      stalled: lastStallReported
    });
    actionActive = false;

    // Only ordinary bounded policy-action handoffs preserve continuity.
    // Manual/world/pathfinder/lifecycle ownership changes reset attribution.
    if (reason === "controls_cleared") {
      lastActionEndedAt = now;
    } else {
      reset();
    }
  }

  return { beginAction, observe, endAction, reset };
}

module.exports = {
  DEFAULT_STUCK_SAMPLES,
  DEFAULT_PROGRESS_EPSILON,
  DEFAULT_ACTION_CONTINUITY_MS,
  MOVEMENT_ACTIONS,
  MOVEMENT_GROUPS,
  createPolicyMovementFeedback
};
