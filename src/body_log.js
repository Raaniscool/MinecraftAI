"use strict";

const VISIBLE_EVENTS = new Set([
  "logged_in",
  "spawned",
  "death",
  "respawn",
  "kicked",
  "adapter_error",
  "adapter_disconnected",
  "health_decreased",
  "health_increased",
  "hunger_decreased",
  "hunger_increased",
  "entity_attack_started",
  "entity_attack_completed",
  "entity_attack_rejected",
  "entity_attack_failed",
  "eating_started",
  "eating_completed",
  "eating_unverified",
  "eating_failed",
  "block_placement_started",
  "block_placement_completed",
  "block_placement_rejected",
  "block_placement_failed",
  "crafting_cycle_started",
  "crafting_cycle_finished",
  "crafting_cycle_failed",
  "block_autonomy_cycle_started",
  "block_autonomy_cycle_finished",
  "block_autonomy_cycle_failed",
  "food_harvest_started",
  "food_harvest_result",
  "food_harvest_failed",
  "user_command_received",
  "user_command_completed",
  "user_command_failed",
  "user_command_paused",
  "action_failed",
  "action_rejected",
  "control_override"
]);

const DETAIL_KEYS = [
  "target_name",
  "target_id",
  "distance",
  "success",
  "reason",
  "message",
  "current",
  "previous",
  "health",
  "hunger",
  "food_item",
  "item_name",
  "block_name",
  "planned_action",
  "action",
  "output",
  "trigger",
  "position",
  "food_before",
  "food_after",
  "command",
  "category",
  "requested_count",
  "inventory_count",
  "reason"
];

function compactValue(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") return value.replace(/\s+/g, " ").slice(0, 90);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.length ? `[${value.length}]` : "[]";
  if (typeof value === "object") {
    if (["x", "y", "z"].every(key => Number.isFinite(value[key]))) {
      return `(${value.x},${value.y},${value.z})`;
    }
    return "{…}";
  }
  return String(value);
}

function formatBodyLog(eventType, details = {}, options = {}) {
  const verbose = options.verbose === true ||
    process.env.MINEBRAIN_BODY_LOG_LEVEL === "verbose";
  if (!verbose && !VISIBLE_EVENTS.has(eventType)) return "";

  const time = new Date().toLocaleTimeString("en-US", { hour12: false });
  const fields = [];
  for (const key of DETAIL_KEYS) {
    if (!Object.prototype.hasOwnProperty.call(details, key)) continue;
    const value = compactValue(details[key]);
    if (value !== null) fields.push(`${key}=${value}`);
  }
  const suffix = fields.length ? ` | ${fields.join(" ")}` : "";
  const prefix = eventType === "adapter_error" || eventType.endsWith("_failed")
    ? "ERROR"
    : eventType === "kicked" || eventType === "death"
      ? "WARN"
      : "BODY";
  return `[${prefix} ${time}] ${eventType}${suffix}`;
}

module.exports = { formatBodyLog, VISIBLE_EVENTS };
