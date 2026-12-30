"use strict";

const DEFAULT_STUCK_SAMPLES = 3;
const DEFAULT_PROGRESS_EPSILON = 0.18;
const DEFAULT_ACTION_CONTINUITY_MS = 2500;
const MOVEMENT_GROUPS = Object.freeze({
  forward: "forward",
  forward_jump: "forward",
  backward: "backward",
  strafe_left: "left",
  strafe_right: "right"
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
  let awaitingRecovery = false;
  let actionActive = false;
  let lastActionEndedAt = 0;

  function readPosition(position) {
    if (!position) return null;
    const point = { x: Number(position.x), y: Number(position.y), z: Number(position.z) };
    return Object.values(point).every(Number.isFinite) ? point : null;
  }

  function reset() {
    actionName = null;
    movementGroup = null;
    observationSequence = null;
    lastPosition = null;
    noProgressSamples = 0;
    lastStallReported = false;
    awaitingRecovery = false;
    actionActive = false;
    lastActionEndedAt = 0;
  }

  function beginAction(name, position, sequence = null) {
    const nextName = MOVEMENT_ACTIONS.has(name) ? name : null;
    const nextGroup = nextName ? MOVEMENT_GROUPS[nextName] : null;
    const now = clock();
    const withinContinuity = lastActionEndedAt > 0 &&
      now - lastActionEndedAt >= 0 && now - lastActionEndedAt <= continuityMs;
    const wasStalled = lastStallReported || awaitingRecovery;
    const canContinue = nextGroup && nextGroup === movementGroup && withinContinuity;

    if (!canContinue) {
      noProgressSamples = 0;
      lastStallReported = false;
      awaitingRecovery = Boolean(nextGroup && wasStalled && withinContinuity);
      lastPosition = nextGroup ? readPosition(position) : null;
    }

    actionName = nextName;
    movementGroup = nextGroup;
    observationSequence = Number.isInteger(sequence) && sequence > 0 ? sequence : null;
    actionActive = Boolean(nextGroup);
    if (!nextGroup) {
      lastActionEndedAt = now;
      lastPosition = null;
    }
  }

  function observe(position) {
    const now = clock();
    if (!movementGroup) return { checked: false, reason: "no_active_movement_action" };
    if (!actionActive && (!lastActionEndedAt || now - lastActionEndedAt > continuityMs)) {
      reset();
      return { checked: false, reason: "movement_observation_window_expired" };
    }
    const current = readPosition(position);
    if (!current) return { checked: false, reason: "position_unavailable" };
    if (!lastPosition) {
      lastPosition = current;
      return { checked: true, moved: false, reason: "baseline_created" };
    }

    // Vertical movement from jumping does not count as travel progress.
    const distance = Math.hypot(current.x - lastPosition.x, current.z - lastPosition.z);
    lastPosition = current;
    if (distance >= progressEpsilon) {
      const recovered = lastStallReported || awaitingRecovery;
      noProgressSamples = 0;
      lastStallReported = false;
      awaitingRecovery = false;
      if (recovered) {
        recordEvent("policy_movement_recovered", {
          action_name: actionName,
          movement_group: movementGroup,
          observation_sequence: observationSequence,
          distance_moved: Number(distance.toFixed(2))
        });
      }
      return { checked: true, moved: true, distance };
    }

    noProgressSamples += 1;
    if (noProgressSamples >= stuckSamples && !lastStallReported) {
      lastStallReported = true;
      recordEvent("policy_movement_stalled", {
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
    recordEvent("policy_movement_action_ended", {
      action_name: actionName,
      movement_group: movementGroup,
      observation_sequence: observationSequence,
      reason,
      no_progress_samples: noProgressSamples,
      stalled: lastStallReported
    });
    actionActive = false;
    lastActionEndedAt = now;

    // Normal control handoffs are short: preserve the no-progress streak so
    // consecutive one-second policy actions can be recognized as one stuck pattern.
    // Death, respawn, disconnection, and other lifecycle changes clear it,
    // even when the previous action already timed out.
    if (reason !== "controls_cleared") reset();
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
