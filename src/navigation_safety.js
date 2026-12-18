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
const HOSTILE_EVADE_DISTANCE = 6;
const HOSTILE_EMERGENCY_DISTANCE = 3.25;
const HOSTILE_CRITICAL_HEALTH = 8;
const HOSTILE_GROUP_DISTANCE = 5;
const HOSTILE_GROUP_SIZE = 2;
const LOW_HEALTH_GROUP_THRESHOLD = 12;
const HOSTILE_CONTACT_DISTANCE = 0.9;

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

function shouldEvadeThreat(observation, threat) {
  if (!threat) return false;
  const distance = Number(threat.distance);
  if (!Number.isFinite(distance) || distance < 0) return false;
  if (distance <= HOSTILE_EMERGENCY_DISTANCE) return true;

  const health = Number(observation && observation.health);
  if (
    Number.isFinite(health) &&
    health <= HOSTILE_CRITICAL_HEALTH &&
    distance <= HOSTILE_EVADE_DISTANCE
  ) return true;

  const hostileCount = Number(
    observation &&
    observation.navigation &&
    observation.navigation.hostile_count
  );
  return (
    Number.isFinite(hostileCount) &&
    hostileCount >= HOSTILE_GROUP_SIZE &&
    Number.isFinite(health) &&
    health <= LOW_HEALTH_GROUP_THRESHOLD &&
    distance <= HOSTILE_GROUP_DISTANCE
  );
}

function shouldEmergencyRetreat(observation, threat) {
  if (!threat) return false;
  const distance = Number(threat.distance);
  if (!Number.isFinite(distance) || distance < 0) return false;
  if (distance <= HOSTILE_CONTACT_DISTANCE) return true;

  const health = Number(observation && observation.health);
  if (Number.isFinite(health) && health <= HOSTILE_CRITICAL_HEALTH && distance <= HOSTILE_EVADE_DISTANCE) {
    return true;
  }

  const hostileCount = Number(observation && observation.navigation && observation.navigation.hostile_count);
  return Number.isFinite(hostileCount) && hostileCount >= HOSTILE_GROUP_SIZE &&
    Number.isFinite(health) && health <= LOW_HEALTH_GROUP_THRESHOLD &&
    distance <= HOSTILE_GROUP_DISTANCE;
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

function directionHeading(direction, yaw) {
  const offsets = {
    forward: 0,
    left: -Math.PI / 2,
    right: Math.PI / 2,
    back: Math.PI
  };
  return yaw + offsets[direction];
}

function pathIsUsable(path) {
  return Boolean(path) && (path.status === "clear" || path.status === "step_up");
}

function pathAction(path) {
  return path && path.status === "step_up" ? "forward_jump" : "forward";
}

function hostileOverride(observation, paths, threat) {
  const position = observation.position || {};
  const hostilePosition = threat.position || {};
  const x = Number(position.x) - Number(hostilePosition.x);
  const z = Number(position.z) - Number(hostilePosition.z);
  const length = Math.hypot(x, z);

  if (!Number.isFinite(length) || length < 0.001) {
    return {
      kind: "recovery",
      action_name: "jump",
      duration_ticks: 6,
      reason: "hostile_contact_jump_probe",
      hostile_name: threat.name,
      hostile_distance: threat.distance
    };
  }

  const away = { x: x / length, z: z / length };
  const yaw = Number(observation.orientation && observation.orientation.yaw) || 0;
  const vectors = {
    forward: { x: -Math.sin(yaw), z: Math.cos(yaw) },
    left: { x: Math.cos(yaw), z: Math.sin(yaw) },
    right: { x: -Math.cos(yaw), z: -Math.sin(yaw) },
    back: { x: Math.sin(yaw), z: -Math.cos(yaw) }
  };

  const choices = Object.keys(vectors)
    .filter(direction => pathIsUsable(paths[direction]))
    .map(direction => ({
      direction,
      score: vectors[direction].x * away.x + vectors[direction].z * away.z
    }))
    .sort((a, b) => b.score - a.score);

  if (choices.length === 0) {
    // Do not silently turn an emergency into an idle action. A short vertical
    // jump is a bounded recovery probe; the next observation must reassess it.
    return {
      kind: "recovery",
      action_name: "jump",
      duration_ticks: 6,
      reason: "hostile_no_safe_route_jump_probe",
      hostile_name: threat.name,
      hostile_distance: threat.distance
    };
  }

  // A traversable route is not automatically an escape route. If every
  // available direction points toward (or directly alongside) the hostile,
  // do not choose the least-bad route and move closer. Use a short recovery
  // probe, then reassess from a fresh observation.
  const bestChoice = choices[0];
  if (!bestChoice || bestChoice.score <= 0.05) {
    return {
      kind: "recovery",
      action_name: "jump",
      duration_ticks: 6,
      reason: "hostile_no_away_route_jump_probe",
      hostile_name: threat.name,
      hostile_distance: threat.distance
    };
  }

  const direction = bestChoice.direction;
  const path = paths[direction];
  return {
    kind: "evade",
    direction,
    heading: directionHeading(direction, yaw),
    action_name: pathAction(path),
    duration_ticks: 12,
    sprint: Number(threat.distance) <= 4.5,
    reason: "nearby_hostile",
    hostile_name: threat.name,
    hostile_distance: threat.distance
  };
}

function selectSafetyOverride(actionName, observation) {
  if (!observation || !observation.navigation || !observation.navigation.paths) {
    return null;
  }

  const paths = observation.navigation.paths;
  const threat = observation.navigation.nearest_hostile;
  const yaw = Number(observation.orientation && observation.orientation.yaw) || 0;

  const combatEngaged = Boolean(
    observation.combat &&
    observation.combat.active === true &&
    observation.combat.phase === "engaging"
  );
  const hostileCount = Number(observation.navigation.hostile_count);
  const threatDistance = Number(threat && threat.distance);
  const uncommittedGroupPressure = !combatEngaged &&
    Number.isFinite(hostileCount) &&
    hostileCount >= HOSTILE_GROUP_SIZE &&
    Number.isFinite(threatDistance) &&
    threatDistance <= 4.5;

  if (shouldEmergencyRetreat(observation, threat) ||
      uncommittedGroupPressure ||
      (shouldEvadeThreat(observation, threat) && !combatEngaged)) {
    return hostileOverride(observation, paths, threat);
  }

  const intended = {
    forward: "forward",
    forward_jump: "forward",
    backward: "back",
    strafe_left: "left",
    strafe_right: "right"
  }[actionName];

  if (!intended) return null;

  const intendedPath = paths[intended];
  if (intendedPath && intendedPath.status === "clear") return null;
  if (actionName === "forward_jump" && intendedPath && intendedPath.status === "step_up") {
    return null;
  }
  if (intendedPath && intendedPath.status === "step_up") {
    return {
      kind: "redirect",
      direction: intended,
      heading: directionHeading(intended, yaw),
      action_name: "forward_jump",
      duration_ticks: 8,
      reason: "step_up_required"
    };
  }

  const preferences = {
    forward: ["left", "right", "back"],
    back: ["left", "right", "forward"],
    left: ["forward", "back", "right"],
    right: ["forward", "back", "left"]
  };

  for (const direction of preferences[intended]) {
    if (pathIsUsable(paths[direction])) {
      return {
        kind: "redirect",
        direction,
        heading: directionHeading(direction, yaw),
        action_name: pathAction(paths[direction]),
        duration_ticks: 8,
        reason: "unsafe_path_" + intended
      };
    }
  }

  return {
    kind: "recovery",
    action_name: "jump",
    duration_ticks: 6,
    reason: "no_safe_route_jump_probe_" + intended
  };
}

module.exports = {
  CONDITIONALLY_NEUTRAL_HOSTILE_NAMES,
  HOSTILE_ENTITY_NAMES,
  HOSTILE_EVADE_DISTANCE,
  HOSTILE_EMERGENCY_DISTANCE,
  HOSTILE_CRITICAL_HEALTH,
  HOSTILE_GROUP_DISTANCE,
  HOSTILE_GROUP_SIZE,
  NAVIGATION_AVOID_ENTITY_NAMES,
  isEntityAggressive,
  isHostileEntity,
  scanNavigation,
  selectSafetyOverride,
  shouldEvadeThreat,
  shouldEmergencyRetreat
};
