"use strict";

const LOOK_ACTIONS = new Set(["look_left", "look_right", "look_up", "look_down"]);

function lookTarget(entity, actionName) {
  if (!entity || !Number.isFinite(Number(entity.yaw)) || !Number.isFinite(Number(entity.pitch))) {
    throw new TypeError("The player orientation is unavailable.");
  }
  if (!LOOK_ACTIONS.has(actionName)) {
    throw new TypeError("Unsupported neural look action: " + String(actionName));
  }
  const yawDirection = actionName === "look_left" ? -1 : actionName === "look_right" ? 1 : 0;
  const pitchDirection = actionName === "look_up" ? 1 : actionName === "look_down" ? -1 : 0;
  return {
    yaw: Number(entity.yaw) + yawDirection * 0.35,
    pitch: Math.max(-Math.PI / 2, Math.min(Math.PI / 2, Number(entity.pitch) + pitchDirection * 0.25))
  };
}

async function executePolicyLookAction(options = {}) {
  const bot = options.bot;
  const actionName = options.actionName;
  const observationSequence = options.observationSequence;
  const recordEvent = typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const emitEvent = (name, details) => {
    try {
      recordEvent(name, details);
    } catch (error) {
      console.warn("[MINEBRAIN] Look-action telemetry failed:", error && error.message
        ? error.message
        : String(error));
    }
  };
  const base = {
    source: "neural_policy",
    action_name: actionName,
    attempted: true,
    observation_sequence: observationSequence
  };

  try {
    if (!bot || typeof bot.look !== "function" || !bot.entity) {
      throw new Error("look_api_unavailable");
    }
    const target = lookTarget(bot.entity, actionName);
    await bot.look(target.yaw, target.pitch, true);
    emitEvent("policy_action", {
      action_name: actionName,
      observation_sequence: observationSequence
    });
    emitEvent("action_applied", {
      ...base,
      policy_action_name: actionName,
      safety_overridden: false,
      success: true,
      look_target: target
    });
    return { success: true, action_name: actionName, ...target };
  } catch (error) {
    const failure = {
      ...base,
      success: false,
      reason: "look_action_failed",
      message: error && error.message ? error.message : String(error)
    };
    emitEvent("neural_action_outcome", failure);
    emitEvent("action_failed", failure);
    return { success: false, action_name: actionName, reason: failure.reason, message: failure.message };
  }
}

module.exports = { LOOK_ACTIONS, lookTarget, executePolicyLookAction };
