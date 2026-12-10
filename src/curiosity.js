"use strict";

const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_GOAL_DISTANCE = 28;
const DEFAULT_PERCEPTION_DISTANCE = 10;
const DEFAULT_PERCEPTION_BLOCK_LIMIT = 128;
const MAX_VISITED_CELLS = 5000;
const MAX_SEEN_TYPES = 800;
const MAX_RECENT_GOALS = 16;
const AIR_NAMES = new Set(["air", "cave_air", "void_air"]);

const DIRECTIONS = [
  { name: "north", x: 0, z: -1 },
  { name: "northeast", x: Math.SQRT1_2, z: -Math.SQRT1_2 },
  { name: "east", x: 1, z: 0 },
  { name: "southeast", x: Math.SQRT1_2, z: Math.SQRT1_2 },
  { name: "south", x: 0, z: 1 },
  { name: "southwest", x: -Math.SQRT1_2, z: Math.SQRT1_2 },
  { name: "west", x: -1, z: 0 },
  { name: "northwest", x: -Math.SQRT1_2, z: -Math.SQRT1_2 }
];

function regionKey(position, cellSize = 16) {
  return Math.floor(Number(position.x) / cellSize) + "," +
    Math.floor(Number(position.z) / cellSize);
}

function normalizeState(value) {
  const state = value && typeof value === "object" ? value : {};
  return {
    version: 1,
    visitedRegions: state.visitedRegions && typeof state.visitedRegions === "object"
      ? state.visitedRegions
      : {},
    directionVisits: state.directionVisits && typeof state.directionVisits === "object"
      ? state.directionVisits
      : {},
    seenBlocks: Array.isArray(state.seenBlocks) ? state.seenBlocks : [],
    seenEntities: Array.isArray(state.seenEntities) ? state.seenEntities : [],
    seenPatterns: Array.isArray(state.seenPatterns) ? state.seenPatterns : [],
    recentGoalRegions: Array.isArray(state.recentGoalRegions)
      ? state.recentGoalRegions
      : [],
    lastRegion: typeof state.lastRegion === "string" ? state.lastRegion : null,
    lastDirection: typeof state.lastDirection === "string" ? state.lastDirection : null,
    observations: Number.isFinite(Number(state.observations))
      ? Number(state.observations)
      : 0
  };
}

function boundedPushUnique(list, value, limit) {
  if (list.includes(value)) return false;
  list.push(value);
  if (list.length > limit) list.splice(0, list.length - limit);
  return true;
}

function createCuriosity(bot, options = {}) {
  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const statePath = path.resolve(
    options.statePath || path.join(process.cwd(), "data", "minebrain_curiosity.json")
  );
  const goalDistance = Number.isFinite(Number(options.goalDistance))
    ? Math.max(12, Math.min(48, Number(options.goalDistance)))
    : DEFAULT_GOAL_DISTANCE;
  const perceptionDistance = Number.isFinite(Number(options.perceptionDistance))
    ? Math.max(4, Math.min(16, Number(options.perceptionDistance)))
    : DEFAULT_PERCEPTION_DISTANCE;

  let state = normalizeState(null);
  let latest = null;

  function loadState() {
    try {
      if (fs.existsSync(statePath)) {
        state = normalizeState(JSON.parse(fs.readFileSync(statePath, "utf8")));
      }
    } catch (error) {
      recordEvent("curiosity_memory_load_failed", {
        message: error && error.message ? error.message : String(error)
      });
      state = normalizeState(null);
    }
  }

  function saveState() {
    try {
      fs.mkdirSync(path.dirname(statePath), { recursive: true });
      const temporaryPath = statePath + ".tmp";
      fs.writeFileSync(temporaryPath, JSON.stringify(state, null, 2), "utf8");
      fs.renameSync(temporaryPath, statePath);
    } catch (error) {
      recordEvent("curiosity_memory_save_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
  }

  function rememberRegion(position) {
    const key = regionKey(position);
    if (state.lastRegion === key) return { key, entered: false };

    state.visitedRegions[key] = (Number(state.visitedRegions[key]) || 0) + 1;
    state.lastRegion = key;

    const regionKeys = Object.keys(state.visitedRegions);
    if (regionKeys.length > MAX_VISITED_CELLS) {
      const oldest = regionKeys.slice(0, regionKeys.length - MAX_VISITED_CELLS);
      for (const oldKey of oldest) delete state.visitedRegions[oldKey];
    }

    return { key, entered: true };
  }

  function visibleBlocks() {
    if (
      !bot ||
      typeof bot.findBlocks !== "function" ||
      typeof bot.blockAt !== "function" ||
      !bot.entity ||
      !bot.entity.position
    ) return [];

    let positions = [];
    try {
      positions = bot.findBlocks({
        matching: block => Boolean(block && block.name && !AIR_NAMES.has(block.name)),
        maxDistance: perceptionDistance,
        count: DEFAULT_PERCEPTION_BLOCK_LIMIT
      });
    } catch (error) {
      recordEvent("curiosity_perception_failed", {
        sensor: "nearby_blocks",
        message: error && error.message ? error.message : String(error)
      });
      return [];
    }

    if (!Array.isArray(positions)) return [];
    const result = [];

    for (const position of positions) {
      const block = bot.blockAt(position);
      if (!block || !block.name || AIR_NAMES.has(block.name)) continue;
      if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(block)) continue;

      result.push({
        name: block.name,
        position: {
          x: Number(block.position.x),
          y: Number(block.position.y),
          z: Number(block.position.z)
        },
        distance: Number(block.position.distanceTo(bot.entity.position).toFixed(2))
      });
    }

    return result;
  }

  function nearbyEntityTypes() {
    if (!bot || !bot.entities || !bot.entity || !bot.entity.position) return [];
    const types = new Set();

    for (const entity of Object.values(bot.entities)) {
      if (!entity || entity === bot.entity || !entity.position) continue;
      if (entity.position.distanceTo(bot.entity.position) > perceptionDistance + 3) continue;
      const type = String(entity.name || entity.type || "unknown").toLowerCase();
      if (type === "item") continue;
      types.add(type);
    }

    return [...types].sort();
  }

  function observe() {
    if (!bot || !bot.entity || !bot.entity.position) return null;

    const position = bot.entity.position;
    const region = rememberRegion(position);
    const blocks = visibleBlocks();
    const blockTypes = [...new Set(blocks.map(block => block.name))].sort();
    const entityTypes = nearbyEntityTypes();
    const newBlocks = [];
    const newEntities = [];

    for (const name of blockTypes) {
      if (boundedPushUnique(state.seenBlocks, name, MAX_SEEN_TYPES)) {
        newBlocks.push(name);
      }
    }
    for (const name of entityTypes) {
      if (boundedPushUnique(state.seenEntities, name, MAX_SEEN_TYPES)) {
        newEntities.push(name);
      }
    }

    const pattern = blockTypes.join("|") + "::" + entityTypes.join("|");
    const newPattern = boundedPushUnique(state.seenPatterns, pattern, MAX_SEEN_TYPES);
    state.observations += 1;

    const noveltyScore =
      (region.entered ? 1.5 : 0) +
      newBlocks.length * 2.0 +
      newEntities.length * 2.5 +
      (newPattern ? 0.75 : 0);

    latest = {
      region: region.key,
      new_region: region.entered,
      visible_block_types: blockTypes,
      visible_blocks: blocks.slice(0, 48),
      nearby_entity_types: entityTypes,
      new_block_types: newBlocks,
      new_entity_types: newEntities,
      new_environment_pattern: newPattern,
      novelty_score: Number(noveltyScore.toFixed(2)),
      observation_number: state.observations
    };

    if (
      region.entered ||
      newBlocks.length > 0 ||
      newEntities.length > 0 ||
      newPattern
    ) {
      saveState();
      recordEvent("curiosity_discovery", latest);
    }

    return latest;
  }

  function chooseGoal(origin) {
    if (!origin || !Number.isFinite(Number(origin.x)) || !Number.isFinite(Number(origin.z))) {
      return null;
    }

    const candidates = DIRECTIONS.map((direction, index) => {
      const target = {
        x: Math.round(Number(origin.x) + direction.x * goalDistance),
        z: Math.round(Number(origin.z) + direction.z * goalDistance)
      };
      const region = regionKey(target);
      const visits = Number(state.visitedRegions[region]) || 0;
      const directionVisits = Number(state.directionVisits[direction.name]) || 0;
      const recentlyTargeted = state.recentGoalRegions.includes(region);
      const sameDirection = state.lastDirection === direction.name;

      const stableVariation = (
        Math.abs(Math.sin((Number(origin.x) + index * 13.7) * 0.17 +
          (Number(origin.z) - index * 7.1) * 0.11)) * 0.035
      );
      const score =
        1 / (1 + directionVisits) +
        0.65 / (1 + visits) -
        (recentlyTargeted ? 0.45 : 0) -
        (sameDirection ? 0.12 : 0) +
        stableVariation;

      return {
        ...target,
        direction: direction.name,
        region,
        direction_visits: directionVisits,
        region_visits: visits,
        curiosity_score: Number(score.toFixed(4))
      };
    });

    candidates.sort((a, b) => b.curiosity_score - a.curiosity_score);
    const selected = candidates[0];
    if (!selected) return null;

    state.directionVisits[selected.direction] =
      (Number(state.directionVisits[selected.direction]) || 0) + 1;
    state.lastDirection = selected.direction;
    boundedPushUnique(state.recentGoalRegions, selected.region, MAX_RECENT_GOALS);
    saveState();

    recordEvent("curiosity_goal_selected", {
      target: { x: selected.x, z: selected.z },
      direction: selected.direction,
      region: selected.region,
      curiosity_score: selected.curiosity_score,
      region_visits: selected.region_visits,
      direction_visits: selected.direction_visits,
      reason: "novelty_and_underexplored_direction"
    });

    return selected;
  }

  function summary() {
    return {
      visited_region_count: Object.keys(state.visitedRegions).length,
      known_block_type_count: state.seenBlocks.length,
      known_entity_type_count: state.seenEntities.length,
      known_environment_pattern_count: state.seenPatterns.length,
      observations: state.observations,
      latest
    };
  }

  loadState();

  return {
    observe,
    chooseGoal,
    summary,
    get latest() {
      return latest;
    }
  };
}

module.exports = {
  DEFAULT_GOAL_DISTANCE,
  DEFAULT_PERCEPTION_DISTANCE,
  DIRECTIONS,
  createCuriosity,
  regionKey
};
