"use strict";

const MAX_ATTACK_DISTANCE = 4.5;
const ATTACK_COOLDOWN_MS = 900;
const ATTACKABLE_ENTITY_TYPES = new Set([
  "ambient",
  "animal",
  "hostile",
  "mob",
  "passive",
  "water_creature"
]);

function isAttackableEntity(entity) {
  // minecraft-data uses several living-mob categories across versions.
  // Exclude players, armor-stand-like "living" entities, projectiles and objects.
  return Boolean(
    entity &&
    !entity.username &&
    entity.type !== "player" &&
    typeof entity.type === "string" &&
    ATTACKABLE_ENTITY_TYPES.has(entity.type)
  );
}

function entityDistance(bot, entity) {
  if (!bot || !bot.entity || !bot.entity.position || !entity || !entity.position) {
    return Infinity;
  }
  if (typeof entity.position.distanceTo === "function") {
    const distance = Number(entity.position.distanceTo(bot.entity.position));
    return Number.isFinite(distance) ? distance : Infinity;
  }
  const dx = Number(entity.position.x) - Number(bot.entity.position.x);
  const dy = Number(entity.position.y) - Number(bot.entity.position.y);
  const dz = Number(entity.position.z) - Number(bot.entity.position.z);
  const distance = Math.sqrt(dx * dx + dy * dy + dz * dz);
  return Number.isFinite(distance) ? distance : Infinity;
}

function createEntityAttack(bot, options = {}) {
  const recordEvent = typeof options.recordEvent === "function"
    ? options.recordEvent
    : () => {};
  const clock = typeof options.clock === "function" ? options.clock : Date.now;
  const cooldownMs = Number.isFinite(Number(options.cooldownMs))
    ? Math.max(300, Math.min(5000, Number(options.cooldownMs)))
    : ATTACK_COOLDOWN_MS;
  let busy = false;
  let lastAttackAt = -Infinity;

  async function attackTarget(entityId) {
    if (!bot || !bot.entity || !bot.entity.position || !bot.entities) {
      return { success: false, reason: "bot_not_ready" };
    }
    if (busy) return { success: false, reason: "attack_already_in_progress" };
    if (typeof bot.attack !== "function") {
      return { success: false, reason: "attack_api_unavailable" };
    }
    const target = bot.entities[entityId] || Object.values(bot.entities).find(entity =>
      entity && String(entity.id) === String(entityId)
    );
    if (!isAttackableEntity(target)) {
      return { success: false, reason: "target_not_attackable_entity" };
    }
    if (!target.position) {
      return { success: false, reason: "target_position_unavailable" };
    }
    const distance = entityDistance(bot, target);
    if (distance > MAX_ATTACK_DISTANCE) {
      return {
        success: false,
        reason: "target_too_far",
        distance: Number.isFinite(distance) ? Number(distance.toFixed(2)) : null
      };
    }
    if (typeof bot.canSeeEntity === "function" && !bot.canSeeEntity(target)) {
      return { success: false, reason: "target_not_visible" };
    }
    const now = Number(clock());
    if (!Number.isFinite(now) || now - lastAttackAt < cooldownMs) {
      return { success: false, reason: "attack_cooldown" };
    }
    busy = true;
    try {
      // Weapon choice and equipping belong to the neural policy.
      await bot.attack(target);
      if (typeof bot.waitForTicks === "function") await bot.waitForTicks(2);
      lastAttackAt = Number(clock());
      const result = {
        success: true,
        reason: "entity_attack_issued",
        target_id: target.id,
        target_name: target.name || "unknown",
        distance: Number(distance.toFixed(2)),
        held_item: bot.heldItem && bot.heldItem.name ? bot.heldItem.name : "unarmed",
        damage_confirmed: false
      };
      recordEvent("entity_attack_issued", result);
      return result;
    } catch (error) {
      const result = {
        success: false,
        reason: "entity_attack_failed",
        target_id: target.id,
        target_name: target.name || "unknown",
        message: error && error.message ? error.message : String(error)
      };
      recordEvent("entity_attack_failed", result);
      return result;
    } finally {
      busy = false;
    }
  }

  return {
    attackTarget,
    get busy() { return busy; },
    get lastAttackAt() { return lastAttackAt; }
  };
}

module.exports = { ATTACK_COOLDOWN_MS, MAX_ATTACK_DISTANCE, createEntityAttack, entityDistance, isAttackableEntity };
