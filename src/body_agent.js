"use strict";

const mineflayer = require("mineflayer");
const { createMemoryBridge } = require("./memory_bridge");
const { createBlockInteraction } = require("./block_interaction");
const { createBlockAutonomy } = require("./block_autonomy");
const { createCuriosity } = require("./curiosity");
const { createInventorySnapshot, inventorySignature } = require("./inventory_perception");
const { createInteractability, INTERACTION_ACTIONS } = require("./interactability");
const { createCraftingAutonomy } = require("./crafting_autonomy");
const { pathfinder } = require("mineflayer-pathfinder");
const { createGoalNavigator } = require("./goal_navigation");
const {
  HOSTILE_ENTITY_NAMES,
  HOSTILE_EVADE_DISTANCE,
  isHostileEntity,
  scanNavigation,
  selectSafetyOverride
} = require("./navigation_safety");

const CONTROL_NAMES = [
  "forward",
  "back",
  "left",
  "right",
  "jump",
  "sneak",
  "sprint",
  "attack",
  "use"
];

const ACTION_CONTROLS = {
  idle: [],
  forward: ["forward"],
  backward: ["back"],
  strafe_left: ["left"],
  strafe_right: ["right"],
  jump: ["jump"],
  forward_jump: ["forward", "jump"],
  look_left: [],
  look_right: []
};

const ACTION_INTERVAL_MS = 1000;
const BLOCK_TASK = String(process.env.MINEBRAIN_TASK || "").trim().toLowerCase();
const BLOCK_AUTONOMY_MODE = String(process.env.MINEBRAIN_AUTONOMY || "").trim().toLowerCase();
const BLOCK_AUTONOMY_INTERVAL_MS = 20000;
const CURIOSITY_ENABLED = BLOCK_AUTONOMY_MODE === "curious";
const CURIOSITY_INTERVAL_MS = 5000;
const CRAFTING_INTERVAL_MS = 30000;
const memory = createMemoryBridge({
  host: "127.0.0.1",
  port: 8765,
  agentId: "minebrain-001"
});

let bot = null;
let observationNumber = 0;
let previousHealth = null;
let previousFood = null;
let previousNearbyEntityIds = new Set();
let observationTimer = null;
let actionTimer = null;
let lastObservation = null;
let navigator = null;
let blockInteraction = null;
let blockAutonomy = null;
let curiosity = null;
let craftingAutonomy = null;
let interactability = null;
const INTERACTION_ACTION_SET = new Set(INTERACTION_ACTIONS);
let lastInventorySignature = null;
let curiosityTimer = null;
let craftingInitialTimer = null;
let craftingTimer = null;
let blockTaskTimer = null;
let blockTaskStarted = false;
let blockAutonomyInitialTimer = null;
let blockAutonomyTimer = null;
let worldActionBusy = false;
let shuttingDown = false;

function recordEvent(eventType, details = {}) {
  const event = {
    ...details,
    event_type: eventType,
    timestamp: new Date().toISOString()
  };

  console.log("[MINEBRAIN EVENT]", eventType, details);
  memory.send("event", event);
}

function clearControls() {
  if (!bot) return;

  try {
    if (typeof bot.clearControlStates === "function") {
      bot.clearControlStates();
      return;
    }
  } catch (error) {
    console.warn("[BODY] clearControlStates failed:", error.message);
  }

  for (const control of CONTROL_NAMES) {
    try {
      bot.setControlState(control, false);
    } catch {
      // Keep clearing the remaining controls if one control is unavailable.
    }
  }
}

function clearBlockAutonomyTimers() {
  if (blockAutonomyInitialTimer) clearTimeout(blockAutonomyInitialTimer);
  if (blockAutonomyTimer) clearInterval(blockAutonomyTimer);
  blockAutonomyInitialTimer = null;
  blockAutonomyTimer = null;
}

function clearCuriosityTimers() {
  if (curiosityTimer) clearInterval(curiosityTimer);
  if (craftingInitialTimer) clearTimeout(craftingInitialTimer);
  if (craftingTimer) clearInterval(craftingTimer);
  curiosityTimer = null;
  craftingInitialTimer = null;
  craftingTimer = null;
}

function runCuriosityObservation(trigger = "scheduled") {
  if (!curiosity || !bot || !bot.entity || shuttingDown) return;
  try {
    const result = curiosity.observe();
    if (result) {
      recordEvent("curiosity_observation", {
        trigger,
        region: result.region,
        new_region: result.new_region,
        novelty_score: result.novelty_score,
        visible_block_types: result.visible_block_types,
        nearby_entity_types: result.nearby_entity_types
      });
    }
  } catch (error) {
    recordEvent("curiosity_observation_failed", {
      trigger,
      message: error && error.message ? error.message : String(error)
    });
  }
}

function startCuriositySystems(trigger = "spawn") {
  if (!CURIOSITY_ENABLED || !curiosity || shuttingDown || curiosityTimer) return;

  runCuriosityObservation(trigger + "_initial");
  curiosityTimer = setInterval(() => {
    runCuriosityObservation("scheduled");
  }, CURIOSITY_INTERVAL_MS);

  craftingInitialTimer = setTimeout(() => {
    craftingInitialTimer = null;
    void runCraftingCycle(trigger + "_initial");
    craftingTimer = setInterval(() => {
      void runCraftingCycle("scheduled");
    }, CRAFTING_INTERVAL_MS);
  }, 12000);
}

async function runCraftingCycle(trigger = "scheduled") {
  if (
    !CURIOSITY_ENABLED ||
    !bot ||
    !bot.entity ||
    !craftingAutonomy ||
    worldActionBusy ||
    shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) return;

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (threat && Number(threat.distance) <= HOSTILE_EVADE_DISTANCE) {
    recordEvent("crafting_paused", {
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    });
    return;
  }

  const decision = craftingAutonomy.chooseDecision();
  if (decision.action === "idle") {
    try {
      await craftingAutonomy.runCycle(trigger, decision);
    } catch (error) {
      recordEvent("crafting_cycle_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
    return;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("autonomous_crafting");
  recordEvent("crafting_cycle_started", {
    trigger,
    planned_action: decision.action,
    output: decision.output || "crafting_table",
    reason: decision.reason
  });

  try {
    const result = await craftingAutonomy.runCycle(trigger, decision);
    recordEvent("crafting_cycle_finished", result);
  } catch (error) {
    recordEvent("crafting_cycle_failed", {
      message: error && error.message ? error.message : String(error)
    });
  } finally {
    worldActionBusy = false;
    if (!shuttingDown && bot && bot.entity && Number(bot.health) > 0 && navigator) {
      try {
        navigator.start("autonomous_crafting_finished");
        const currentThreat = lastObservation && lastObservation.navigation
          ? lastObservation.navigation.nearest_hostile
          : null;
        if (currentThreat && Number(currentThreat.distance) <= HOSTILE_EVADE_DISTANCE) {
          navigator.suspendForThreat(currentThreat);
        }
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after crafting:", error.message);
      }
    }
  }
}

async function runAutonomousBlockCycle(trigger = "scheduled") {
  if (
    !bot || !bot.entity || !blockAutonomy || worldActionBusy || shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) return;

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (threat && Number(threat.distance) <= HOSTILE_EVADE_DISTANCE) {
    recordEvent("block_autonomy_paused", {
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    });
    return;
  }

  const decision = blockAutonomy.chooseDecision();
  if (decision.action === "idle") {
    recordEvent("block_autonomy_cycle_started", { trigger, planned_action: "idle" });
    try {
      const result = await blockAutonomy.runCycle(trigger, decision);
      recordEvent("block_autonomy_cycle_finished", result);
    } catch (error) {
      recordEvent("block_autonomy_cycle_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
    return;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("autonomous_block_action");
  recordEvent("block_autonomy_cycle_started", {
    trigger,
    planned_action: decision.action,
    intent: decision.intent || null
  });

  try {
    const result = await blockAutonomy.runCycle(trigger, decision);
    recordEvent("block_autonomy_cycle_finished", result);
  } catch (error) {
    recordEvent("block_autonomy_cycle_failed", {
      message: error && error.message ? error.message : String(error)
    });
  } finally {
    worldActionBusy = false;
    if (!shuttingDown && bot && bot.entity && Number(bot.health) > 0 && navigator) {
      try {
        navigator.start("autonomous_block_action_finished");
        const currentThreat = lastObservation && lastObservation.navigation
          ? lastObservation.navigation.nearest_hostile
          : null;
        if (currentThreat && Number(currentThreat.distance) <= HOSTILE_EVADE_DISTANCE) {
          navigator.suspendForThreat(currentThreat);
        }
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after autonomous block action:", error.message);
      }
    }
  }
}

function startBlockAutonomyLoop(trigger = "spawn") {
  if (
    (BLOCK_AUTONOMY_MODE !== "blocks" && !CURIOSITY_ENABLED) ||
    !blockAutonomy ||
    shuttingDown ||
    blockAutonomyInitialTimer ||
    blockAutonomyTimer
  ) return;

  recordEvent("block_autonomy_enabled", {
    mode: BLOCK_AUTONOMY_MODE,
    interval_ms: BLOCK_AUTONOMY_INTERVAL_MS,
    max_actions_per_run: blockAutonomy.maxActions,
    search_distance: 6,
    marker_distance: 24
  });
  blockAutonomyInitialTimer = setTimeout(() => {
    blockAutonomyInitialTimer = null;
    void runAutonomousBlockCycle(trigger + "_initial");
    blockAutonomyTimer = setInterval(() => {
      void runAutonomousBlockCycle("scheduled");
    }, BLOCK_AUTONOMY_INTERVAL_MS);
  }, 6000);
}

async function runBlockBreakTrial(trigger = "configured_task") {
  if (!bot || !bot.entity || !blockInteraction || worldActionBusy || shuttingDown) return;

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (threat && Number(threat.distance) <= HOSTILE_EVADE_DISTANCE) {
    recordEvent("block_task_skipped", {
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    });
    return;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("block_interaction");

  recordEvent("block_task_started", {
    task: "break_one_nearby_ground_block",
    trigger,
    max_distance: 4
  });

  try {
    const result = await blockInteraction.breakNearestSafeBlock({ maxDistance: 4 });
    recordEvent("block_task_result", {
      task: "break_one_nearby_ground_block",
      ...result
    });
  } catch (error) {
    recordEvent("block_task_failed", {
      task: "break_one_nearby_ground_block",
      message: error && error.message ? error.message : String(error)
    });
  } finally {
    worldActionBusy = false;
    if (!shuttingDown && bot && bot.entity && Number(bot.health) > 0 && navigator) {
      try {
        navigator.start("block_task_finished");
        const currentThreat = lastObservation && lastObservation.navigation
          ? lastObservation.navigation.nearest_hostile
          : null;
        if (
          currentThreat &&
          Number(currentThreat.distance) <= HOSTILE_EVADE_DISTANCE
        ) {
          navigator.suspendForThreat(currentThreat);
        }
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after block interaction:", error.message);
      }
    }
  }
}

async function runInteractionAction(action, policy, observationSequence) {
  if (!interactability || !bot || !bot.entity || shuttingDown) {
    recordEvent("interaction_action_rejected", {
      action_name: action && action.name ? action.name : "unknown",
      reason: "interactability_not_ready"
    });
    return;
  }
  if (worldActionBusy || interactability.isBusy()) {
    recordEvent("interaction_action_rejected", {
      action_name: action.name,
      reason: "world_interaction_busy"
    });
    return;
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (threat && Number(threat.distance) <= HOSTILE_EVADE_DISTANCE) {
    recordEvent("interaction_action_rejected", {
      action_name: action.name,
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    });
    return;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("neural_interaction");

  recordEvent("interaction_action_started", {
    action_name: action.name,
    observation_sequence: observationSequence,
    parameters: {
      position: action.position || null,
      slot: Number.isInteger(action.slot) ? action.slot : null,
      destination: action.destination || null,
      mouse_button: Number.isInteger(action.mouse_button) ? action.mouse_button : null
    }
  });

  const equipmentDestinations = [
    "hand",
    "head",
    "torso",
    "legs",
    "feet",
    "off-hand"
  ];
  const interactionRequest = { ...action };

  if (action.name === "window_click") {
    interactionRequest.slot = action.window_slot;
  } else if (action.name === "inventory_equip") {
    interactionRequest.slot = action.inventory_slot;
    interactionRequest.destination = equipmentDestinations[action.equipment_destination];
  } else if (action.name === "inventory_unequip") {
    interactionRequest.destination = equipmentDestinations[action.equipment_destination];
  } else if (action.name === "inventory_select_hotbar") {
    interactionRequest.slot = action.hotbar_slot;
  }

  try {
    const result = await interactability.execute(interactionRequest);
    recordEvent("interaction_action_finished", {
      action_name: action.name,
      success: Boolean(result && result.success),
      reason: result && result.reason ? result.reason : null,
      block_name: result && result.block_name ? result.block_name : null,
      position: result && result.position ? result.position : action.position || null,
      slot: result && Number.isInteger(result.slot) ? result.slot : null,
      destination: result && result.destination ? result.destination : null,
      window_open: Boolean(result && result.window && result.window.is_open)
    });
  } catch (error) {
    recordEvent("interaction_action_failed", {
      action_name: action.name,
      message: error && error.message ? error.message : String(error)
    });
  } finally {
    worldActionBusy = false;
    const interactionState = interactability ? interactability.observe() : null;
    const windowOpen = Boolean(
      interactionState && interactionState.window && interactionState.window.is_open
    );
    if (
      !windowOpen &&
      !shuttingDown &&
      bot &&
      bot.entity &&
      Number(bot.health) > 0 &&
      navigator
    ) {
      try {
        navigator.start("neural_interaction_finished");
        const currentThreat = lastObservation && lastObservation.navigation
          ? lastObservation.navigation.nearest_hostile
          : null;
        if (currentThreat && Number(currentThreat.distance) <= HOSTILE_EVADE_DISTANCE) {
          navigator.suspendForThreat(currentThreat);
        }
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after interaction:", error.message);
      }
    }
  }
}

function applyAction(action, policy, observationSequence) {
  if (
    !bot ||
    !bot.entity ||
    shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) return;

  if (!action || typeof action.name !== "string") {
    console.warn("[BODY] Rejected malformed action from Python.");
    return;
  }

  if (INTERACTION_ACTION_SET.has(action.name)) {
    void runInteractionAction(action, policy, observationSequence);
    return;
  }

  const policyControls = ACTION_CONTROLS[action.name];
  if (!policyControls) {
    console.warn("[BODY] Rejected non-allowlisted action:", action.name);
    recordEvent("action_rejected", {
      action_name: action.name,
      reason: "not_allowlisted"
    });
    return;
  }

  const rawDuration = Number(action.duration_ticks);
  if (!Number.isFinite(rawDuration)) {
    console.warn("[BODY] Rejected action with invalid duration.");
    return;
  }

  if (worldActionBusy) {
    recordEvent("control_override", {
      controller: "block_interaction",
      policy_action: action.name,
      reason: "world_interaction"
    });
    return;
  }

  if (
    interactability &&
    interactability.observe().window.is_open
  ) {
    recordEvent("control_override", {
      controller: "open_interaction_window",
      policy_action: action.name,
      reason: "window_must_be_closed_before_movement"
    });
    return;
  }

  if (navigator && navigator.isControlling()) {
    recordEvent("control_override", {
      controller: "goal_pathfinder",
      policy_action: action.name,
      reason: "goal_navigation",
      target: navigator.target
    });
    console.log(
      "[MINEBRAIN PLANNER] A* navigation controls movement; policy action",
      action.name,
      "was recorded but not executed."
    );
    return;
  }

  let executedActionName = action.name;
  let controlList = [...policyControls];
  let durationTicks = Math.max(1, Math.min(20, Math.floor(rawDuration)));
  let safetyOverride = null;

  if (lastObservation) {
    safetyOverride = selectSafetyOverride(action.name, lastObservation);
  }

  if (safetyOverride) {
    executedActionName = safetyOverride.action_name;
    const overrideControls = ACTION_CONTROLS[executedActionName];
    if (!overrideControls) {
      console.warn("[BODY] Safety layer returned an invalid action; stopping.");
      executedActionName = "idle";
      controlList = [];
    } else {
      controlList = [...overrideControls];
    }

    if (Number.isFinite(safetyOverride.heading)) {
      bot.look(safetyOverride.heading, bot.entity.pitch, true).catch(error => {
        console.warn("[BODY] Safety turn failed:", error.message);
      });
    }

    if (safetyOverride.sprint && Number(bot.food) > 6) {
      controlList.push("sprint");
    }

    const requestedDuration = Number(safetyOverride.duration_ticks);
    if (Number.isFinite(requestedDuration)) {
      durationTicks = Math.max(1, Math.min(20, Math.floor(requestedDuration)));
    }

    recordEvent("safety_override", {
      policy_action: action.name,
      executed_action: executedActionName,
      reason: safetyOverride.reason,
      direction: safetyOverride.direction || null,
      hostile_name: safetyOverride.hostile_name || null,
      hostile_distance: Number.isFinite(Number(safetyOverride.hostile_distance))
        ? Number(Number(safetyOverride.hostile_distance).toFixed(2))
        : null
    });
  } else if (action.name === "look_left" || action.name === "look_right") {
    const direction = action.name === "look_left" ? -1 : 1;
    const nextYaw = bot.entity.yaw + direction * 0.35;

    bot.look(nextYaw, bot.entity.pitch, true).catch(error => {
      console.warn("[BODY] Look action failed:", error.message);
    });
  }

  if (actionTimer) clearTimeout(actionTimer);
  clearControls();

  for (const control of controlList) {
    bot.setControlState(control, true);
  }

  actionTimer = setTimeout(() => {
    clearControls();
    actionTimer = null;
  }, durationTicks * 50);

  const policyValue =
    policy && Number.isFinite(policy.value_estimate)
      ? Number(policy.value_estimate.toFixed(4))
      : null;

  console.log(
    "[MINEBRAIN ACTION]",
    executedActionName,
    safetyOverride ? "(safety override from " + action.name + ")" : "",
    "|",
    durationTicks,
    "ticks",
    "| observation",
    observationSequence,
    "| value estimate",
    policyValue
  );

  recordEvent("action_applied", {
    action_name: executedActionName,
    policy_action_name: action.name,
    safety_overridden: Boolean(safetyOverride),
    duration_ticks: durationTicks,
    observation_sequence: observationSequence
  });
}

function getObservation() {
  if (!bot || !bot.entity || !bot.entity.position) return null;

  const position = bot.entity.position;
  const blockBelow = bot.blockAt(position.offset(0, -1, 0));
  const velocity = bot.entity.velocity || { x: 0, y: 0, z: 0 };

  const nearbyEntities = Object.values(bot.entities)
    .filter(entity => {
      if (!entity || entity === bot.entity || !entity.position) return false;
      return entity.position.distanceTo(position) <= 8;
    })
    .map(entity => ({
      entity_id: entity.id,
      name: entity.name || "unknown",
      username: entity.username || null,
      type: entity.type || "unknown",
      hostile: isHostileEntity(entity),
      position: {
        x: Number(entity.position.x.toFixed(2)),
        y: Number(entity.position.y.toFixed(2)),
        z: Number(entity.position.z.toFixed(2))
      },
      distance: Number(entity.position.distanceTo(position).toFixed(2))
    }));

  const hostiles = nearbyEntities
    .filter(entity => entity.hostile)
    .sort((a, b) => a.distance - b.distance);
  const navigation = scanNavigation(bot);
  navigation.hostile_count = hostiles.length;
  navigation.nearest_hostile = hostiles.length > 0 ? hostiles[0] : null;

  return {
    observation_id: ++observationNumber,
    timestamp: new Date().toISOString(),

    position: {
      x: Number(position.x.toFixed(2)),
      y: Number(position.y.toFixed(2)),
      z: Number(position.z.toFixed(2))
    },

    orientation: {
      yaw: Number(bot.entity.yaw.toFixed(3)),
      pitch: Number(bot.entity.pitch.toFixed(3))
    },

    velocity: {
      x: Number(velocity.x.toFixed(3)),
      y: Number(velocity.y.toFixed(3)),
      z: Number(velocity.z.toFixed(3))
    },

    on_ground: Boolean(bot.entity.onGround),
    health: Number.isFinite(bot.health) ? bot.health : null,
    hunger: Number.isFinite(bot.food) ? bot.food : null,

    environment: {
      block_below: blockBelow ? blockBelow.name : null,
      dimension: bot.game ? bot.game.dimension : null,
      time_of_day: bot.time && Number.isFinite(Number(bot.time.timeOfDay))
        ? Number(bot.time.timeOfDay)
        : null,
      day: bot.time && Number.isFinite(Number(bot.time.day))
        ? Number(bot.time.day)
        : null,
      is_day: bot.time && typeof bot.time.isDay === "boolean"
        ? bot.time.isDay
        : null,
      weather: bot.isRaining ? "rain" : "clear"
    },

    inventory: createInventorySnapshot(bot),
    interaction: interactability
      ? interactability.observe()
      : {
          candidates: [],
          window: {
            is_open: false,
            window_id: null,
            window_type: null,
            slot_count: 0,
            cursor_item: null,
            slots: []
          }
        },
    curiosity: curiosity ? curiosity.latest : null,
    navigation,
    nearby_entities: nearbyEntities
  };
}

function observe() {
  const observation = getObservation();
  if (!observation) return;

  lastObservation = observation;

  const inventory = observation.inventory || createInventorySnapshot(bot);
  const signature = inventorySignature(inventory);
  if (signature !== lastInventorySignature) {
    recordEvent("inventory_snapshot", inventory);
    lastInventorySignature = signature;
  }

  if (navigator) {
    const threat = observation.navigation.nearest_hostile;
    if (threat && Number(threat.distance) <= HOSTILE_EVADE_DISTANCE) {
      if (worldActionBusy && blockAutonomy && blockAutonomy.isDigging()) {
        blockAutonomy.cancelCurrentDig("hostile_nearby");
      } else if (worldActionBusy && blockInteraction && blockInteraction.isBusy()) {
        blockInteraction.cancelCurrentDig("hostile_nearby");
      } else if (!worldActionBusy) {
        navigator.suspendForThreat(threat);
      }
    } else if (navigator.isSuspended() && !worldActionBusy) {
      if (actionTimer) clearTimeout(actionTimer);
      actionTimer = null;
      clearControls();
      navigator.resumeAfterThreat();
    }
  }

  console.log("\n[MINEBRAIN OBSERVATION]");
  console.log(JSON.stringify(observation, null, 2));

  const currentNearbyIds = new Set();

  for (const entity of observation.nearby_entities) {
    const entityKey = String(entity.entity_id);
    currentNearbyIds.add(entityKey);

    if (!previousNearbyEntityIds.has(entityKey)) {
      recordEvent("entity_entered_range", { entity });
    }
  }

  for (const entityId of previousNearbyEntityIds) {
    if (!currentNearbyIds.has(entityId)) {
      recordEvent("entity_left_range", { entity_id: entityId });
    }
  }

  previousNearbyEntityIds = currentNearbyIds;
  memory.send("observation", observation);
}

function startBody() {
  memory.setActionHandler(applyAction);

  bot = mineflayer.createBot({
    host: "127.0.0.1",
    port: 25565,
    username: "MINEBRAIN",
    auth: "offline",
    version: "1.21.11"
  });
  bot.loadPlugin(pathfinder);

  bot.once("login", () => {
    console.log("[MINEBRAIN] Logged in.");
    recordEvent("logged_in");
  });

  bot.once("spawn", () => {
    console.log("[MINEBRAIN] Spawned. Neural policy, A* goal navigation, and safety enabled.");

    if (!blockInteraction) {
      blockInteraction = createBlockInteraction(bot, { recordEvent });
    }
    if (!blockAutonomy) {
      blockAutonomy = createBlockAutonomy(bot, {
        recordEvent,
        maxActions: 6,
        searchDistance: 6,
        minimumResourceCount: 8,
        markerTravelDistance: 24,
        minimumMarkerStack: 4
      });
    }

    if (!curiosity) {
      curiosity = createCuriosity(bot, { recordEvent });
    }
    if (!craftingAutonomy) {
      craftingAutonomy = createCraftingAutonomy(bot, { recordEvent });
    }
    if (!interactability) {
      interactability = createInteractability(bot, { recordEvent });
    }
    lastInventorySignature = null;

    if (!navigator) {
      navigator = createGoalNavigator(bot, {
        recordEvent,
        hostileEntityNames: [...HOSTILE_ENTITY_NAMES],
        goalProvider: CURIOSITY_ENABLED ? curiosity.chooseGoal : null
      });
    }
    try {
      navigator.start("spawn");
    } catch (error) {
      console.error("[MINEBRAIN PLANNER] Could not start goal navigation:", error.message);
      recordEvent("navigation_start_failed", { message: error.message });
    }

    previousHealth = Number.isFinite(bot.health) ? bot.health : null;
    previousFood = Number.isFinite(bot.food) ? bot.food : null;

    recordEvent("spawned", {
      position: {
        x: Number(bot.entity.position.x.toFixed(2)),
        y: Number(bot.entity.position.y.toFixed(2)),
        z: Number(bot.entity.position.z.toFixed(2))
      }
    });

    observe();

    if (BLOCK_AUTONOMY_MODE === "blocks" || CURIOSITY_ENABLED) {
      startBlockAutonomyLoop("spawn");
    }
    if (CURIOSITY_ENABLED) {
      startCuriositySystems("spawn");
    }

    if (BLOCK_AUTONOMY_MODE !== "blocks" && BLOCK_TASK === "break_dirt" && !blockTaskStarted) {
      blockTaskStarted = true;
      blockTaskTimer = setTimeout(() => {
        blockTaskTimer = null;
        void runBlockBreakTrial("environment_task");
      }, 1500);
    }

    if (observationTimer) clearInterval(observationTimer);
    observationTimer = setInterval(observe, ACTION_INTERVAL_MS);
  });

  bot.on("health", () => {
    const currentHealth = bot.health;
    const currentFood = bot.food;

    if (
      previousHealth !== null &&
      Number.isFinite(currentHealth) &&
      currentHealth !== previousHealth
    ) {
      const eventType =
        currentHealth < previousHealth ? "health_decreased" : "health_increased";

      recordEvent(eventType, {
        previous: previousHealth,
        current: currentHealth
      });
    }

    if (
      previousFood !== null &&
      Number.isFinite(currentFood) &&
      currentFood !== previousFood
    ) {
      const eventType =
        currentFood < previousFood ? "hunger_decreased" : "hunger_increased";

      recordEvent(eventType, {
        previous: previousFood,
        current: currentFood
      });
    }

    previousHealth = Number.isFinite(currentHealth)
      ? currentHealth
      : previousHealth;
    previousFood = Number.isFinite(currentFood) ? currentFood : previousFood;
  });

  bot.on("death", () => {
    clearBlockAutonomyTimers();
    clearCuriosityTimers();
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("death");
    if (blockTaskTimer) clearTimeout(blockTaskTimer);
    blockTaskTimer = null;
    if (actionTimer) clearTimeout(actionTimer);
    actionTimer = null;
    clearControls();
    if (navigator) navigator.stop("death");
    recordEvent("death");
  });

  bot.on("respawn", () => {
    previousNearbyEntityIds.clear();
    recordEvent("respawn");

    lastInventorySignature = null;
    if (navigator) {
      setTimeout(() => {
        if (!shuttingDown && bot && bot.entity) {
          try {
            navigator.start("respawn");
            startBlockAutonomyLoop("respawn");
            startCuriositySystems("respawn");
          } catch (error) {
            console.warn("[MINEBRAIN PLANNER] Could not restart after respawn:", error.message);
          }
        }
      }, 500);
    }
  });

  bot.on("kicked", reason => {
    recordEvent("kicked", { reason: String(reason) });
  });

  bot.on("error", error => {
    console.error("[MINEBRAIN ERROR]", error.message);
    recordEvent("adapter_error", { message: error.message });
  });

  bot.on("end", () => {
    console.log("[MINEBRAIN] Disconnected.");

    clearBlockAutonomyTimers();
    clearCuriosityTimers();
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("adapter_disconnected");
    if (blockTaskTimer) clearTimeout(blockTaskTimer);
    blockTaskTimer = null;
    if (observationTimer) clearInterval(observationTimer);
    if (actionTimer) clearTimeout(actionTimer);

    observationTimer = null;
    actionTimer = null;
    if (navigator) navigator.stop("adapter_disconnected");
    recordEvent("adapter_disconnected");
    memory.close();
  });
}

process.once("SIGINT", () => {
  if (shuttingDown) return;
  shuttingDown = true;

  console.log("\n[MINEBRAIN] Shutdown requested.");
  recordEvent("shutdown_requested");

  clearBlockAutonomyTimers();
  clearCuriosityTimers();
  if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("shutdown");
  if (blockTaskTimer) clearTimeout(blockTaskTimer);
  blockTaskTimer = null;
  if (observationTimer) clearInterval(observationTimer);
  if (actionTimer) clearTimeout(actionTimer);
  observationTimer = null;
  actionTimer = null;
  clearControls();

  if (navigator) navigator.stop("shutdown");

  if (bot && typeof bot.quit === "function") {
    bot.quit("MINEBRAIN local shutdown");
  } else {
    memory.close();
  }
});

memory.connect()
  .then(() => {
    console.log("[MINEBRAIN] Agent:", memory.agentId);
    console.log("[MINEBRAIN] Run:", memory.runId);
    startBody();
  })
  .catch(error => {
    console.error("[MINEBRAIN] Startup failed:", error.message);
    process.exitCode = 1;
  });
