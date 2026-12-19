"use strict";

const MAX_INTERACTION_DISTANCE = 4.5;

function isInteractableEntity(entity) {
  return Boolean(entity && !entity.username && entity.type !== "player");
}

function distanceBetween(a, b) {
  if (!a || !b) return Infinity;
  if (typeof a.distanceTo === "function") {
    const distance = Number(a.distanceTo(b));
    return Number.isFinite(distance) ? distance : Infinity;
  }
  const dx = Number(a.x) - Number(b.x);
  const dy = Number(a.y) - Number(b.y);
  const dz = Number(a.z) - Number(b.z);
  const distance = Math.sqrt(dx * dx + dy * dy + dz * dz);
  return Number.isFinite(distance) ? distance : Infinity;
}

async function activateEntity(bot, entityOrId, options = {}) {
  const entity = entityOrId && typeof entityOrId === "object"
    ? entityOrId
    : bot && bot.entities
      ? bot.entities[entityOrId] || Object.values(bot.entities).find(candidate =>
          candidate && String(candidate.id) === String(entityOrId))
      : null;

  if (!bot || !bot.entity || !bot.entity.position) {
    return { success: false, reason: "bot_not_ready" };
  }
  if (!isInteractableEntity(entity)) {
    return { success: false, reason: "entity_not_interactable" };
  }
  if (!entity.position) {
    return { success: false, reason: "entity_position_unavailable" };
  }

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(1, Math.min(MAX_INTERACTION_DISTANCE, Number(options.maxDistance)))
    : MAX_INTERACTION_DISTANCE;
  const distance = distanceBetween(entity.position, bot.entity.position);
  if (distance > maxDistance) {
    return {
      success: false,
      reason: "entity_too_far",
      distance: Number.isFinite(distance) ? Number(distance.toFixed(2)) : null
    };
  }
  if (typeof bot.canSeeEntity === "function" && !bot.canSeeEntity(entity)) {
    return { success: false, reason: "entity_not_visible" };
  }
  if (typeof bot.activateEntity !== "function") {
    return { success: false, reason: "entity_activation_unavailable" };
  }

  try {
    await bot.activateEntity(entity);
    return {
      success: true,
      entity_id: entity.id,
      entity_name: entity.name || "unknown",
      distance: Number(distance.toFixed(2))
    };
  } catch (error) {
    return {
      success: false,
      reason: "entity_activation_failed",
      message: error && error.message ? error.message : String(error)
    };
  }
}

module.exports = {
  MAX_INTERACTION_DISTANCE,
  activateEntity,
  distanceBetween,
  isInteractableEntity
};
