"use strict";

const DEFAULT_STUCK_SAMPLES = 3;
const DEFAULT_PROGRESS_EPSILON = 0.18;
const MOVEMENT_ACTIONS = new Set(["forward", "backward", "strafe_left", "strafe_right", "forward_jump"]);

function createPolicyMovementFeedback(options = {}) {
  const recordEvent = typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const stuckSamples = Number.isFinite(Number(options.stuckSamples))
    ? Math.max(2, Math.min(10, Math.floor(Number(options.stuckSamples))))
    : DEFAULT_STUCK_SAMPLES;
  const progressEpsilon = Number.isFinite(Number(options.progressEpsilon))
    ? Math.max(0.05, Math.min(1, Number(options.progressEpsilon)))
    : DEFAULT_PROGRESS_EPSILON;
  let actionName = null;
  let lastPosition = null;
  let noProgressSamples = 0;
  let lastStallReported = false;

  function readPosition(position) {
    if (!position) return null;
    const point = { x: Number(position.x), y: Number(position.y), z: Number(position.z) };
    return Object.values(point).every(Number.isFinite) ? point : null;
  }

  function beginAction(name, position) {
    actionName = MOVEMENT_ACTIONS.has(name) ? name : null;
    lastPosition = actionName ? readPosition(position) : null;
    noProgressSamples = 0;
    lastStallReported = false;
  }

  function observe(position) {
    if (!actionName) return { checked: false, reason: "no_active_movement_action" };
    const current = readPosition(position);
    if (!current) return { checked: false, reason: "position_unavailable" };
    if (!lastPosition) {
      lastPosition = current;
      return { checked: true, moved: false, reason: "baseline_created" };
    }
    const distance = Math.hypot(current.x - lastPosition.x, current.z - lastPosition.z);
    lastPosition = current;
    if (distance >= progressEpsilon) {
      const recovered = lastStallReported;
      noProgressSamples = 0;
      lastStallReported = false;
      if (recovered) recordEvent("policy_movement_recovered", {
        action_name: actionName,
        distance_moved: Number(distance.toFixed(2))
      });
      return { checked: true, moved: true, distance };
    }
    noProgressSamples += 1;
    if (noProgressSamples >= stuckSamples && !lastStallReported) {
      lastStallReported = true;
      recordEvent("policy_movement_stalled", {
        action_name: actionName,
        consecutive_no_progress_samples: noProgressSamples,
        required_samples: stuckSamples,
        progress_epsilon: progressEpsilon,
        position: current,
        note: "Telemetry only. No direction or action was forced."
      });
      return { checked: true, moved: false, stalled: true };
    }
    return { checked: true, moved: false, consecutive_no_progress_samples: noProgressSamples, stalled: lastStallReported };
  }

  function endAction(reason = "ended") {
    if (actionName) recordEvent("policy_movement_action_ended", {
      action_name: actionName,
      reason,
      no_progress_samples: noProgressSamples,
      stalled: lastStallReported
    });
    actionName = null;
    lastPosition = null;
    noProgressSamples = 0;
    lastStallReported = false;
  }

  return { beginAction, observe, endAction };
}

module.exports = {
  DEFAULT_STUCK_SAMPLES,
  DEFAULT_PROGRESS_EPSILON,
  MOVEMENT_ACTIONS,
  createPolicyMovementFeedback
};
