"use strict";

const { isHostileEntity } = require("./navigation_safety");

const INTERACTABLE_ENTITY_NAMES = new Set([
  "allay",
  "armadillo",
  "camel",
  "cat",
  "chicken",
  "cow",
  "fox",
  "goat",
  "horse",
  "donkey",
  "mule",
  "llama",
  "trader_llama",
  "pig",
  "sheep",
  "sniffer",
  "villager",
  "wandering_trader",
  "wolf"
]);

const MAX_INTERACTION_DISTANCE = 4.5;
const MAX_INTERACTABLE_ENTITIES = 8;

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

function isSafeInteractableEntity(entity) {
  if (!entity || entity.username || entity.type === "player") return false;
  if (isHostileEntity(entity)) return false;
  return INTERACTABLE_ENTITY_NAMES.has(String(entity.name || "").toLowerCase());
}

function findSafeInteractableEntities(bot, options = {}) {
  if (!bot || !bot.entity || !bot.entity.position || !bot.entities) return [];

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(1, Math.min(MAX_INTERACTION_DISTANCE, Number(options.maxDistance)))
    : MAX_INTERACTION_DISTANCE;
  const maxCount = Number.isInteger(options.maxCount)
    ? Math.max(1, Math.min(MAX_INTERACTABLE_ENTITIES, options.maxCount))
    : MAX_INTERACTABLE_ENTITIES;

  return Object.values(bot.entities)
    .filter(entity => isSafeInteractableEntity(entity) && entity.position)
    .map(entity => ({
      entity,
      distance: distanceBetween(entity.position, bot.entity.position)
    }))
    .filter(entry => entry.distance <= maxDistance)
    .filter(entry => typeof bot.canSeeEntity !== "function" || bot.canSeeEntity(entry.entity))
    .sort((a, b) => a.distance - b.distance)
    .slice(0, maxCount)
    .map((entry, index) => ({
      index,
      entity_id: entry.entity.id,
      name: entry.entity.name,
      type: entry.entity.type || "unknown",
      position: {
        x: Number(entry.entity.position.x),
        y: Number(entry.entity.position.y),
        z: Number(entry.entity.position.z)
      },
      distance: Number(entry.distance.toFixed(2)),
      interactable: true
    }));
}

async function activateSafeEntity(bot, entityOrId, options = {}) {
  const entity = entityOrId && typeof entityOrId === "object"
    ? entityOrId
    : bot && bot.entities
      ? bot.entities[entityOrId] || Object.values(bot.entities).find(candidate =>
          candidate && String(candidate.id) === String(entityOrId))
      : null;

  if (!bot || !bot.entity || !bot.entity.position) {
    return { success: false, reason: "bot_not_ready" };
  }
  if (!isSafeInteractableEntity(entity)) {
    return { success: false, reason: "entity_not_allowlisted" };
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

  await bot.activateEntity(entity);
  return {
    success: true,
    entity_id: entity.id,
    entity_name: entity.name,
    distance: Number(distance.toFixed(2))
  };
}

module.exports = {
  INTERACTABLE_ENTITY_NAMES,
  MAX_INTERACTION_DISTANCE,
  MAX_INTERACTABLE_ENTITIES,
  distanceBetween,
  isSafeInteractableEntity,
  findSafeInteractableEntities,
  activateSafeEntity
};
