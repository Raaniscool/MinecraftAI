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
  "damage_taken",
  "hunger_decreased",
  "hunger_increased",
  "status_effect_applied",
  "status_effect_ended",
  "policy_action",
  "entity_attack_started",
  "entity_attack_completed",
  "entity_attack_rejected",
  "entity_attack_failed",
  "eating_started",
  "eating_completed",
  "eating_unverified",
  "eating_failed",
  "block_placement_completed",
  "block_placement_rejected",
  "block_placement_failed",
  "crafting_cycle_finished",
  "crafting_cycle_failed",
  "block_autonomy_cycle_finished",
  "block_autonomy_cycle_failed",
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
  "action_name",
  "target_name",
  "target_id",
  "source_name",
  "source_type",
  "effect_name",
  "effect_id",
  "amplifier",
  "duration",
  "duration_ticks",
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
  "slots",
  "controller"
];

function shortText(value, maxLength = 48) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") {
    return value.replace(/\s+/g, " ").slice(0, maxLength);
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return "";
}

function compactNumber(value) {
  return Number.isFinite(value) ? String(Number(value.toFixed(1))) : "";
}

function targetName(details) {
  return shortText(
    details.target_name || details.source_name || details.effect_name || details.food_item ||
    details.item_name || details.block_name || details.action_name ||
    details.command || details.category
  );
}

function compactSummary(eventType, details) {
  const target = targetName(details);
  const reason = shortText(details.reason || details.message, 42);
  const distance = compactNumber(details.distance);
  const transition = details.previous !== undefined && details.current !== undefined
    ? `${shortText(details.previous, 10)}→${shortText(details.current, 10)}`
    : "";

  switch (eventType) {
    case "logged_in": return "LOGIN";
    case "spawned": return "SPAWN";
    case "death": return "DEATH";
    case "respawn": return "RESPAWN";
    case "kicked": return `KICKED${reason ? ` ${reason}` : ""}`;
    case "adapter_error": return reason || "ERROR";
    case "adapter_disconnected": return "DISCONNECTED";
    case "health_decreased":
    case "health_increased": return `HP ${transition}`.trim();
    case "damage_taken": return `HIT BY ${target || "unknown"}`;
    case "hunger_decreased":
    case "hunger_increased": return `FOOD ${transition}`.trim();
    case "status_effect_applied":
      return `EFFECT +${shortText(details.effect_name || target, 24)} ${Number.isInteger(details.amplifier) ? `L${details.amplifier + 1}` : ""}`.trim();
    case "status_effect_ended":
      return `EFFECT -${shortText(details.effect_name || target, 24)}`.trim();
    case "policy_action":
      return `ACT ${shortText(details.action_name, 32)} ${Number.isFinite(details.duration_ticks) ? `${details.duration_ticks}t` : ""}`.trim();
    case "entity_attack_started":
      return `ATTACK ${target || "target"}${distance ? ` ${distance}m` : ""}`.trim();
    case "entity_attack_completed": return `HIT ${target || "target"}`;
    case "entity_attack_rejected": return `ATTACK BLOCKED ${target || reason}`.trim();
    case "entity_attack_failed": return `ATTACK FAILED ${target || reason}`.trim();
    case "eating_started": return `EAT ${target || "food"}`;
    case "eating_completed": return `ATE ${target || "food"}`;
    case "eating_unverified": return `EAT UNVERIFIED ${target || "food"}`;
    case "eating_failed": return `EAT FAILED ${target || reason}`.trim();
    case "block_placement_completed": return `PLACED ${target || "block"}`;
    case "block_placement_rejected": return `PLACE BLOCKED ${target || reason}`.trim();
    case "block_placement_failed": return `PLACE FAILED ${target || reason}`.trim();
    case "crafting_cycle_finished": return `CRAFTED ${shortText(details.output || target || "item")}`;
    case "crafting_cycle_failed": return `CRAFT FAILED ${target || reason}`.trim();
    case "block_autonomy_cycle_finished": return "GATHER CYCLE DONE";
    case "block_autonomy_cycle_failed": return `GATHER FAILED${reason ? ` ${reason}` : ""}`;
    case "food_harvest_result": return `FOOD HARVEST ${target || (details.success ? "OK" : "NO")}`;
    case "food_harvest_failed": return `FOOD HARVEST FAILED${reason ? ` ${reason}` : ""}`;
    case "user_command_received": return `CMD ${shortText(details.command || target, 42)}`;
    case "user_command_completed": return `CMD DONE ${shortText(details.command || target, 36)}`.trim();
    case "user_command_failed": return `CMD FAILED ${target || reason}`.trim();
    case "user_command_paused": return "PAUSED";
    case "action_failed": return `ACTION FAILED ${target || reason}`.trim();
    case "action_rejected": return `ACTION BLOCKED ${target || reason}`.trim();
    case "control_override": return `CONTROL ${shortText(details.controller || reason, 42)}`.trim();
    default: return shortText(eventType.replace(/_/g, " ").toUpperCase(), 56);
  }
}

function compactValue(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") return shortText(value, 72);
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
  const isError = eventType === "adapter_error" ||
    eventType.endsWith("_failed") || eventType === "action_rejected";
  const isWarning = eventType === "kicked" || eventType === "death" ||
    eventType === "damage_taken" || eventType === "entity_attack_rejected" ||
    eventType === "control_override";
  const prefix = isError ? "ERROR" : isWarning ? "WARN" : "BODY";

  if (!verbose) return `[${time}] ${prefix} ${compactSummary(eventType, details)}`;

  const fields = [];
  for (const key of DETAIL_KEYS) {
    if (!Object.prototype.hasOwnProperty.call(details, key)) continue;
    const value = compactValue(details[key]);
    if (value !== null) fields.push(`${key}=${value}`);
  }
  const suffix = fields.length ? ` | ${fields.join(" ")}` : "";
  return `[${time}] ${prefix} ${eventType}${suffix}`;
}

module.exports = { formatBodyLog, VISIBLE_EVENTS, compactSummary };
