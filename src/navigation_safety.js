"use strict";

const HOSTILE_ENTITY_NAMES = new Set([
  "blaze",
  "bogged",
  "breeze",
  "cave_spider",
  "creeper",
  "drowned",
  "elder_guardian",
  "endermite",
  "enderman",
  "evoker",
  "ghast",
  "giant",
  "guardian",
  "hoglin",
  "husk",
  "illusioner",
  "magma_cube",
  "phantom",
  "pillager",
  "ravager",
  "shulker",
  "silverfish",
  "skeleton",
  "slime",
  "spider",
  "stray",
  "vex",
  "vindicator",
  "warden",
  "witch",
  "wither",
  "wither_skeleton",
  "zoglin",
  "zombie",
  "zombie_villager",
  "zombified_piglin"
]);

const CONDITIONALLY_NEUTRAL_HOSTILE_NAMES = new Set([
  "enderman",
  "spider",
  "zombified_piglin"
]);

const NAVIGATION_AVOID_ENTITY_NAMES = new Set(
  [...HOSTILE_ENTITY_NAMES].filter(
    name => !CONDITIONALLY_NEUTRAL_HOSTILE_NAMES.has(name)
  )
);

const PROBE_DISTANCES = [1.25, 2.25];

function targetMatchesEntity(target, entity) {
  if (!target || !entity) return false;
  if (target === entity) return true;
  if (
    target.id !== undefined &&
    entity.id !== undefined &&
    String(target.id) === String(entity.id)
  ) return true;
  return Boolean(
    target.username &&
    entity.username &&
    String(target.username) === String(entity.username)
  );
}

function hasExplicitAggressionSignal(entity, botEntity = null) {
  if (!entity) return false;
  const explicitFlags = [
    entity.isAngry,
    entity.angry,
    entity.isAggressive,
    entity.is_aggressive,
    entity.aggressive,
    entity.isAttacking
  ];
  if (explicitFlags.some(value => value === true)) return true;

  const targets = [
    entity.target,
    entity.attackTarget,
    entity.attack_target,
    entity.attackingEntity
  ];
  if (targets.some(target => targetMatchesEntity(target, botEntity))) return true;

  // Some adapters expose named metadata; inspect only explicit aggression
  // keys and never assume version-specific numeric metadata indexes.
  const metadata = entity.metadata;
  if (metadata && !Array.isArray(metadata) && typeof metadata === "object") {
    return Object.entries(metadata).some(([key, value]) =>
      /angry|aggress|attacking|attack_target/i.test(key) &&
      (value === true || targetMatchesEntity(value, botEntity))
    );
  }
  return false;
}

function isEntityAggressive(entity, botEntity = null) {
  return hasExplicitAggressionSignal(entity, botEntity);
}

function isHostileEntity(entity, botEntity = null) {
  if (!entity || entity.username || entity.type === "player") return false;
  const name = String(entity.name || "").toLowerCase();
  if (!HOSTILE_ENTITY_NAMES.has(name)) return false;
  if (CONDITIONALLY_NEUTRAL_HOSTILE_NAMES.has(name)) {
    return hasExplicitAggressionSignal(entity, botEntity);
  }
  return true;
}

function blockKind(block) {
  if (!block) return "unknown";
  const name = String(block.name || "").toLowerCase();
  if (name.includes("lava")) return "lava";
  if (block.boundingBox === "empty") return "passable";
  if (block.boundingBox === "block") return "solid";
  return "unknown";
}

function safeBlockAt(bot, position) {
  try {
    return bot.blockAt(position) || null;
  } catch {
    return null;
  }
}

function probeDirection(bot, position, vector) {
  let sawStepUp = false;

  for (const distance of PROBE_DISTANCES) {
    const sample = position.offset(vector.x * distance, 0, vector.z * distance);
    const body = blockKind(safeBlockAt(bot, sample));
    const head = blockKind(safeBlockAt(bot, sample.offset(0, 1, 0)));

    if (body === "lava" || head === "lava") {
      return { status: "lava", distance };
    }
    if (body === "unknown" || head === "unknown") {
      return { status: "unknown", distance };
    }
    if (body === "solid") {
      const overhead = blockKind(safeBlockAt(bot, sample.offset(0, 2, 0)));
      if (head === "passable" && overhead === "passable") {
        sawStepUp = true;
        continue;
      }
      return {
        status: overhead === "unknown" ? "unknown" : "blocked",
        distance
      };
    }
    if (head === "solid") {
      return { status: "blocked", distance };
    }

    const floorOne = blockKind(safeBlockAt(bot, sample.offset(0, -1, 0)));
    const floorTwo = blockKind(safeBlockAt(bot, sample.offset(0, -2, 0)));

    if (floorOne === "lava" || floorTwo === "lava") {
      return { status: "lava", distance };
    }
    if (floorOne === "solid" || floorTwo === "solid") {
      continue;
    }
    if (floorOne === "unknown" || floorTwo === "unknown") {
      return { status: "unknown", distance };
    }
    return { status: "drop", distance };
  }

  return { status: sawStepUp ? "step_up" : "clear", distance: null };
}

function scanNavigation(bot) {
  if (!bot || !bot.entity || !bot.entity.position) {
    return {
      paths: {
        forward: { status: "unknown" },
        left: { status: "unknown" },
        right: { status: "unknown" },
        back: { status: "unknown" }
      }
    };
  }

  const yaw = Number(bot.entity.yaw) || 0;
  const forward = { x: -Math.sin(yaw), z: Math.cos(yaw) };
  const left = { x: Math.cos(yaw), z: Math.sin(yaw) };
  const right = { x: -Math.cos(yaw), z: -Math.sin(yaw) };
  const back = { x: Math.sin(yaw), z: -Math.cos(yaw) };

  return {
    paths: {
      forward: probeDirection(bot, bot.entity.position, forward),
      left: probeDirection(bot, bot.entity.position, left),
      right: probeDirection(bot, bot.entity.position, right),
      back: probeDirection(bot, bot.entity.position, back)
    }
  };
}

module.exports = {
  CONDITIONALLY_NEUTRAL_HOSTILE_NAMES,
  HOSTILE_ENTITY_NAMES,
  NAVIGATION_AVOID_ENTITY_NAMES,
  isEntityAggressive,
  isHostileEntity,
  scanNavigation
};
