"use strict";

const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_GOAL_DISTANCE = 28;
const DEFAULT_PERCEPTION_DISTANCE = 10;
const DEFAULT_PERCEPTION_BLOCK_LIMIT = 128;
const MAX_VISITED_CELLS = 5000;
const MAX_SEEN_TYPES = 800;
const MAX_RECENT_GOALS = 16;
const QUESTION_RETRY_COOLDOWN_MS = 15000;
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
    version: 2,
    visitedRegions: state.visitedRegions && typeof state.visitedRegions === "object"
      ? state.visitedRegions
      : {},
    directionVisits: state.directionVisits && typeof state.directionVisits === "object"
      ? state.directionVisits
      : {},
    seenBlocks: Array.isArray(state.seenBlocks) ? state.seenBlocks : [],
    seenEntities: Array.isArray(state.seenEntities) ? state.seenEntities : [],
    seenPatterns: Array.isArray(state.seenPatterns) ? state.seenPatterns : [],
    seenItems: Array.isArray(state.seenItems) ? state.seenItems : [],
    questions: Array.isArray(state.questions) ? state.questions.slice(-64) : [],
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

function queueQuestion(state, kind, subject, question, priority = 1) {
  const id = String(kind) + ":" + String(subject);
  if (state.questions.some(entry => entry && entry.id === id)) return false;
  state.questions.push({
    id,
    kind,
    subject: String(subject),
    question,
    priority,
    status: "open",
    attempts: 0,
    created_at: new Date().toISOString(),
    last_attempt_at: null,
    last_result: null,
    evidence: []
  });
  if (state.questions.length > 64) {
    const removable = state.questions.findIndex(entry => entry.status !== "open");
    state.questions.splice(removable >= 0 ? removable : 0, 1);
  }
  return true;
}

function openQuestions(state) {
  const now = Date.now();
  return state.questions
    .filter(entry => {
      if (!entry || entry.status !== "open") return false;
      if (!entry.last_attempt_at) return true;
      const attemptedAt = Date.parse(entry.last_attempt_at);
      return !Number.isFinite(attemptedAt) ||
        now - attemptedAt >= QUESTION_RETRY_COOLDOWN_MS;
    })
    .sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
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
    const newItems = [];
    let questionsAdded = 0;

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

    const inventoryItems = bot.inventory && typeof bot.inventory.items === "function"
      ? bot.inventory.items()
      : [];
    for (const item of Array.isArray(inventoryItems) ? inventoryItems : []) {
      const name = item && typeof item.name === "string" ? item.name : null;
      if (name && boundedPushUnique(state.seenItems, name, MAX_SEEN_TYPES)) {
        newItems.push(name);
      }
    }

    for (const name of newBlocks) {
      questionsAdded += Number(queueQuestion(
        state,
        "block",
        name,
        "What can I do with " + name.replace(/_/g, " ") + ", and what changes when I interact with it?",
        2.5
      ));
    }
    for (const name of newEntities) {
      questionsAdded += Number(queueQuestion(
        state,
        "entity",
        name,
        "What does " + name.replace(/_/g, " ") + " do, and can I interact with it safely?",
        2.0
      ));
    }
    for (const name of newItems) {
      questionsAdded += Number(queueQuestion(
        state,
        "item",
        name,
        "What can I use " + name.replace(/_/g, " ") + " for, and what can it help me create?",
        2.2
      ));
    }

    const pattern = blockTypes.join("|") + "::" + entityTypes.join("|");
    const newPattern = boundedPushUnique(state.seenPatterns, pattern, MAX_SEEN_TYPES);
    if (newPattern && pattern !== "::") {
      questionsAdded += Number(queueQuestion(
        state,
        "environment_pattern",
        pattern,
        "Why do these nearby blocks and entities appear together, and what can I learn by exploring this area?",
        1.0
      ));
    }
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
      new_item_types: newItems,
      new_environment_pattern: newPattern,
      novelty_score: Number(noveltyScore.toFixed(2)),
      open_question_count: state.questions.filter(entry => entry && entry.status === "open").length,
      eligible_question_count: openQuestions(state).length,
      questions: openQuestions(state).slice(0, 8).map(entry => ({
        id: entry.id,
        kind: entry.kind,
        subject: entry.subject,
        question: entry.question,
        attempts: entry.attempts,
        evidence: Array.isArray(entry.evidence) ? entry.evidence : [],
        status: entry.status,
        subject_type_id: subjectTypeId(entry)
      })),
      observation_number: state.observations
    };

    if (
      region.entered ||
      newBlocks.length > 0 ||
      newEntities.length > 0 ||
      newItems.length > 0 ||
      newPattern ||
      questionsAdded > 0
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

  function chooseQuestion() {
    const question = openQuestions(state)[0];
    return question ? { ...question } : null;
  }

  function questionAt(index) {
    if (!Number.isInteger(index) || index < 0 || index >= 8) return null;
    const question = openQuestions(state)[index];
    return question ? { ...question } : null;
  }

  function subjectTypeId(question) {
    if (!bot || !bot.registry || !question) return 0;
    const registry = question.kind === "block"
      ? bot.registry.blocksByName
      : question.kind === "entity"
        ? bot.registry.entitiesByName
        : question.kind === "item"
          ? bot.registry.itemsByName
          : null;
    const entry = registry && registry[question.subject];
    return entry && Number.isInteger(entry.id) ? entry.id : 0;
  }

  function recordQuestionResult(questionId, result = {}) {
    const question = state.questions.find(entry =>
      entry && entry.id === questionId && entry.status === "open"
    );
    if (!question) return null;
    question.attempts = Math.max(0, Number(question.attempts) || 0) + 1;
    question.last_attempt_at = new Date().toISOString();
    question.last_result = {
      success: result.success === true,
      answered: result.answered === true,
      reason: typeof result.reason === "string" ? result.reason : "result_recorded",
      evidence: result.evidence || null
    };
    if (!Array.isArray(question.evidence)) question.evidence = [];
    if (result.evidence) {
      question.evidence.push({
        timestamp: question.last_attempt_at,
        success: result.success === true,
        reason: question.last_result.reason,
        details: result.evidence
      });
      if (question.evidence.length > 8) {
        question.evidence = question.evidence.slice(-8);
      }
    }
    const successfulEvidenceCount = question.evidence.filter(entry =>
      entry && entry.success === true
    ).length;
    if (result.answered === true) {
      question.status = "answered";
      question.answered_at = question.last_attempt_at;
    } else if (successfulEvidenceCount >= 3 || result.research_complete === true) {
      question.status = "evidence_ready";
      question.evidence_ready_at = question.last_attempt_at;
    } else if (
      question.attempts >= 3 &&
      result.terminal === true &&
      successfulEvidenceCount === 0
    ) {
      question.status = "parked";
    }
    saveState();
    return { ...question };
  }

  function summary() {
    return {
      visited_region_count: Object.keys(state.visitedRegions).length,
      known_block_type_count: state.seenBlocks.length,
      known_entity_type_count: state.seenEntities.length,
      known_item_type_count: state.seenItems.length,
      known_environment_pattern_count: state.seenPatterns.length,
      open_question_count: state.questions.filter(entry => entry && entry.status === "open").length,
      eligible_question_count: openQuestions(state).length,
      evidence_ready_question_count: state.questions.filter(entry =>
        entry && entry.status === "evidence_ready"
      ).length,
      answered_question_count: state.questions.filter(entry =>
        entry && entry.status === "answered"
      ).length,
      questions: openQuestions(state).slice(0, 8).map(entry => ({
        ...entry,
        subject_type_id: subjectTypeId(entry)
      })),
      recent_questions: state.questions.slice(-16).reverse().map(entry => ({ ...entry })),
      observations: state.observations,
      latest
    };
  }

  loadState();

  return {
    observe,
    chooseGoal,
    chooseQuestion,
    questionAt,
    recordQuestionResult,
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
