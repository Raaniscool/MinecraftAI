"use strict";

const mineflayer = require("mineflayer");
const readline = require("node:readline");
const { parseUserInstruction, COMMAND_HELP } = require("./command_interface");
const { findNearestRipeSweetBerryBush } = require("./food_foraging");
const { createMemoryBridge } = require("./memory_bridge");
const { isSurvivalFallbackEnabled } = require("./survival_config");
const { createBlockInteraction } = require("./block_interaction");
const {
  createBlockAutonomy,
  countItems,
  inventoryItems,
  isWoodStockItem,
  isStoneStockItem,
  isTerrainStockItem,
  collectNearestItemDrop
} = require("./block_autonomy");
const { createCuriosity } = require("./curiosity");
const { createInventorySnapshot, inventorySignature } = require("./inventory_perception");
const { createDashboardTelemetryClient } = require("./dashboard_telemetry");
const { createInteractability, INTERACTION_ACTIONS } = require("./interactability");
const { toInteractabilityRequest } = require("./interaction_action_adapter");
const { createCraftingAutonomy } = require("./crafting_autonomy");
const {
  isSafeInteractableEntity,
  activateSafeEntity
} = require("./entity_interaction");
const {
  createHostileCombat,
  isAttackableHostileEntity
} = require("./hostile_combat");
const { pathfinder } = require("mineflayer-pathfinder");
const { createGoalNavigator } = require("./goal_navigation");
const { createMovementAuthority } = require("./movement_authority");
const { canResumeNavigationAfterAction, isBotAlive, shouldSendPolicyObservation } = require("./navigation_lifecycle");
const {
  NAVIGATION_AVOID_ENTITY_NAMES,
  HOSTILE_EVADE_DISTANCE,
  isEntityAggressive,
  isHostileEntity,
  scanNavigation,
  selectSafetyOverride,
  shouldEvadeThreat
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
const SURVIVAL_FALLBACK_ENABLED = isSurvivalFallbackEnabled();
const BLOCK_AUTONOMY_INTERVAL_MS = 20000;
const CURIOSITY_ENABLED = BLOCK_AUTONOMY_MODE === "curious";
const CURIOSITY_INTERVAL_MS = 5000;
const CURIOSITY_EXPERIMENT_INITIAL_DELAY_MS = 10000;
const CURIOSITY_EXPERIMENT_INTERVAL_MS = 15000;
const CRAFTING_INTERVAL_MS = 30000;
const FOOD_PRIORITY = [
  "cooked_beef", "cooked_porkchop", "cooked_mutton", "cooked_chicken",
  "cooked_rabbit", "cooked_salmon", "cooked_cod", "baked_potato",
  "bread", "pumpkin_pie", "golden_carrot", "carrot", "apple",
  "melon_slice", "sweet_berries", "glow_berries", "dried_kelp",
  "cookie", "beetroot", "chorus_fruit", "beetroot_soup",
  "mushroom_stew", "rabbit_stew", "golden_apple"
];
const FOOD_ITEM_NAMES = new Set(FOOD_PRIORITY);
const memory = createMemoryBridge({
  host: "127.0.0.1",
  port: 8765,
  agentId: "minebrain-001"
});
const dashboardTelemetry = createDashboardTelemetryClient({
  port: Number(process.env.MINEBRAIN_DASHBOARD_TELEMETRY_PORT) || 8766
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
let hostileCombat = null;
let movementAuthority = null;
let activeMovementLease = null;
let pathfinderMovementLease = null;
let combatEngagement = null;
let lastMovementStateSignature = null;
const INTERACTION_ACTION_SET = new Set(INTERACTION_ACTIONS);
let lastInventorySignature = null;
let curiosityTimer = null;
let curiosityExperimentInitialTimer = null;
let curiosityExperimentTimer = null;
let curiosityExperimentBusy = false;
let craftingInitialTimer = null;
let craftingTimer = null;
let blockTaskTimer = null;
let blockTaskStarted = false;
let blockAutonomyInitialTimer = null;
let blockAutonomyTimer = null;
let worldActionBusy = false;
let shuttingDown = false;
let lastCuriosityQuestionId = null;
let activeCuriosityProbe = null;
let userPaused = false;
let activeUserCommand = null;
let commandInterface = null;
let commandTimer = null;
let survivalTimer = null;
let survivalFallbackNoticeLogged = false;
let lastSurvivalWarningAt = 0;
let lastSurvivalEatAt = 0;
let lastFoodSearchEmptyEventAt = 0;

function recordEvent(eventType, details = {}) {
  if (eventType === "navigation_goal_reached" && activeCuriosityProbe && curiosity) {
    const probe = activeCuriosityProbe;
    let observed = null;
    try {
      observed = curiosity.observe();
    } catch (error) {
      console.warn("[MINEBRAIN CURIOSITY] Could not collect route-arrival evidence:", error.message);
    }
    const evidence = {
      reached_target: details.target || null,
      observed_region: observed ? observed.region : null,
      visible_block_types: observed ? observed.visible_block_types : [],
      nearby_entity_types: observed ? observed.nearby_entity_types : [],
      new_block_types: observed ? observed.new_block_types : [],
      new_entity_types: observed ? observed.new_entity_types : [],
      novelty_score: observed ? observed.novelty_score : null
    };
    const updated = curiosity.recordQuestionResult(probe.question_id, {
      success: Boolean(observed),
      answered: false,
      terminal: false,
      reason: observed ? "exploration_arrival_evidence_recorded" : "arrival_observation_unavailable",
      evidence
    });
    recordEvent("curiosity_experiment_evidence", {
      question_id: probe.question_id,
      status: updated ? updated.status : "missing",
      evidence_count: updated && Array.isArray(updated.evidence) ? updated.evidence.length : 0,
      evidence
    });
    if (updated && updated.status === "evidence_ready") {
      activeCuriosityProbe = null;
      recordEvent("curiosity_hypothesis_evidence_ready", {
        question_id: probe.question_id,
        answered: false,
        evidence_count: updated.evidence.length,
        note: "Evidence was gathered repeatedly; no causal explanation has been asserted."
      });
    }
  } else if (eventType === "navigation_goal_failed" && activeCuriosityProbe && curiosity) {
    const probe = activeCuriosityProbe;
    const updated = curiosity.recordQuestionResult(probe.question_id, {
      success: false,
      answered: false,
      terminal: false,
      reason: details.reason || "exploration_route_failed",
      evidence: { failed_target: details.target || null }
    });
    activeCuriosityProbe = null;
    recordEvent("curiosity_experiment_evidence", {
      question_id: probe.question_id,
      status: updated ? updated.status : "missing",
      reason: details.reason || "exploration_route_failed"
    });
  } else if (eventType === "navigation_stopped" && activeCuriosityProbe) {
    recordEvent("curiosity_experiment_interrupted", {
      question_id: activeCuriosityProbe.question_id,
      reason: details.reason || "navigation_stopped"
    });
    activeCuriosityProbe = null;
  }

  const event = {
    ...details,
    event_type: eventType,
    timestamp: new Date().toISOString()
  };

  console.log("[MINEBRAIN EVENT]", eventType, details);
  memory.send("event", event);
  dashboardTelemetry.send({
    type: "event",
    payload: {
      event_type: eventType,
      timestamp: event.timestamp,
      data: details
    }
  });
}

function canResumeNavigation(windowOpen = false) {
  return canResumeNavigationAfterAction({
    userPaused,
    shuttingDown,
    botReady: Boolean(bot && bot.entity),
    health: bot && bot.health,
    windowOpen,
    manualCommandActive: activeUserCommand !== null
  }) && Boolean(navigator);
}

function clearControls() {
  if (bot) {
    try {
      if (typeof bot.clearControlStates === "function") {
        bot.clearControlStates();
      } else {
        for (const control of CONTROL_NAMES) {
          try {
            bot.setControlState(control, false);
          } catch {
            // Keep clearing the remaining controls if one control is unavailable.
          }
        }
      }
    } catch (error) {
      console.warn("[BODY] clearControlStates failed:", error.message);
    }
  }

  if (activeMovementLease && movementAuthority) {
    movementAuthority.release(activeMovementLease, "controls_cleared");
    activeMovementLease = null;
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
  if (curiosityExperimentInitialTimer) clearTimeout(curiosityExperimentInitialTimer);
  if (curiosityExperimentTimer) clearInterval(curiosityExperimentTimer);
  if (craftingInitialTimer) clearTimeout(craftingInitialTimer);
  if (craftingTimer) clearInterval(craftingTimer);
  curiosityTimer = null;
  curiosityExperimentInitialTimer = null;
  curiosityExperimentTimer = null;
  craftingInitialTimer = null;
  craftingTimer = null;
}

function runCuriosityObservation(trigger = "scheduled") {
  if (!curiosity || !bot || !bot.entity || shuttingDown || userPaused) return;
  try {
    const result = curiosity.observe();
    if (result) {
      recordEvent("curiosity_observation", {
        trigger,
        region: result.region,
        new_region: result.new_region,
        novelty_score: result.novelty_score,
        visible_block_types: result.visible_block_types,
        nearby_entity_types: result.nearby_entity_types,
        new_item_types: result.new_item_types,
        open_question_count: result.open_question_count
      });
      const question = curiosity.chooseQuestion();
      if (question && question.id !== lastCuriosityQuestionId) {
        lastCuriosityQuestionId = question.id;
        recordEvent("curiosity_question_raised", {
          question_id: question.id,
          kind: question.kind,
          subject: question.subject,
          question: question.question,
          priority: question.priority
        });
      }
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

  curiosityExperimentInitialTimer = setTimeout(() => {
    curiosityExperimentInitialTimer = null;
    void runCuriosityExperiment(null, "curiosity_scheduler_initial");
    curiosityExperimentTimer = setInterval(() => {
      void runCuriosityExperiment(null, "curiosity_scheduler");
    }, CURIOSITY_EXPERIMENT_INTERVAL_MS);
  }, CURIOSITY_EXPERIMENT_INITIAL_DELAY_MS);

  craftingInitialTimer = setTimeout(() => {
    craftingInitialTimer = null;
    void runCraftingCycle(trigger + "_initial");
    craftingTimer = setInterval(() => {
      void runCraftingCycle("scheduled");
    }, CRAFTING_INTERVAL_MS);
  }, 12000);
}

async function runCraftingCycle(trigger = "scheduled", plannedDecision = null) {
  if (
    !bot ||
    !bot.entity ||
    !craftingAutonomy ||
    worldActionBusy ||
    userPaused ||
    shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) {
    return { success: false, action: "craft", reason: "crafting_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, action: "craft", reason: "interaction_window_open" };
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
    const result = {
      success: false,
      action: "craft",
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    };
    recordEvent("crafting_paused", result);
    return result;
  }

  const decision = plannedDecision || craftingAutonomy.chooseDecision();
  if (decision.action === "idle") {
    const result = await craftingAutonomy.runCycle(trigger, decision);
    recordEvent("crafting_cycle_finished", result);
    return result;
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
    return result;
  } catch (error) {
    const result = {
      success: false,
      action: decision.action,
      reason: "crafting_cycle_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("crafting_cycle_failed", result);
    return result;
  } finally {
    worldActionBusy = false;
    if (canResumeNavigation()) {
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
async function runAutonomousBlockCycle(trigger = "scheduled", plannedDecision = null) {
  if (
    !bot || !bot.entity || !blockAutonomy || worldActionBusy || shuttingDown || userPaused ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) return { success: false, action: "idle", reason: "gathering_unavailable" };
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, action: "idle", reason: "interaction_window_open" };
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
    const result = {
      success: false,
      action: "idle",
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    };
    recordEvent("block_autonomy_paused", result);
    return result;
  }

  const decision = plannedDecision || blockAutonomy.chooseDecision();
  if (trigger === "neural_policy" && decision.action !== "break") {
    return { success: false, action: "idle", reason: "no_gatherable_resource_available" };
  }
  if (decision.action === "idle") {
    recordEvent("block_autonomy_cycle_started", { trigger, planned_action: "idle" });
    const result = await blockAutonomy.runCycle(trigger, decision);
    recordEvent("block_autonomy_cycle_finished", result);
    return result;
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
    return result;
  } catch (error) {
    const result = {
      success: false,
      action: decision.action,
      reason: "block_autonomy_cycle_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("block_autonomy_cycle_failed", result);
    return result;
  } finally {
    worldActionBusy = false;
    if (canResumeNavigation()) {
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
  if (
    !bot ||
    !bot.entity ||
    !blockInteraction ||
    worldActionBusy ||
    userPaused ||
    shuttingDown ||
    !isBotAlive(bot.health)
  ) return;

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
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
    if (canResumeNavigation()) {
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
    const rejected = { success: false, reason: "interactability_not_ready" };
    recordEvent("interaction_action_rejected", {
      action_name: action && action.name ? action.name : "unknown",
      ...rejected
    });
    return rejected;
  }
  if (worldActionBusy || interactability.isBusy()) {
    const rejected = { success: false, reason: "world_interaction_busy" };
    recordEvent("interaction_action_rejected", {
      action_name: action.name,
      ...rejected
    });
    return rejected;
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
    const rejected = {
      success: false,
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      hostile_distance: Number(threat.distance)
    };
    recordEvent("interaction_action_rejected", {
      action_name: action.name,
      ...rejected
    });
    return rejected;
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
      target_index: Number.isInteger(action.target_index) ? action.target_index : null,
      window_slot: Number.isInteger(action.window_slot) ? action.window_slot : null,
      mouse_button: Number.isInteger(action.mouse_button) ? action.mouse_button : null,
      inventory_slot: Number.isInteger(action.inventory_slot) ? action.inventory_slot : null,
      equipment_destination: Number.isInteger(action.equipment_destination)
        ? action.equipment_destination
        : null,
      hotbar_slot: Number.isInteger(action.hotbar_slot) ? action.hotbar_slot : null,
      activate_target_index: Number.isInteger(action.activate_target_index)
        ? action.activate_target_index
        : null
    }
  });

  try {
    const interactionRequest = toInteractabilityRequest(action);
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
    return result;
  } catch (error) {
    const failure = {
      success: false,
      reason: "interaction_action_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("interaction_action_failed", {
      action_name: action.name,
      ...failure
    });
    return failure;
  } finally {
    worldActionBusy = false;
    const interactionState = interactability ? interactability.observe() : null;
    const windowOpen = Boolean(
      interactionState && interactionState.window && interactionState.window.is_open
    );
    if (canResumeNavigation(windowOpen)) {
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

async function runHostileDefenseAction(observationSequence) {
  if (
    !bot || !bot.entity || !hostileCombat ||
    worldActionBusy || shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) {
    return { success: false, reason: "hostile_defense_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_attackable_hostile
    : null;
  if (!threat || threat.attackable_hostile !== true || !Number.isInteger(threat.entity_id)) {
    return { success: false, reason: "no_attackable_hostile_target_observed" };
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("neural_hostile_defense");
  recordEvent("hostile_defense_started", {
    target_id: threat.entity_id,
    target_name: threat.name || "unknown",
    distance: threat.distance,
    observation_sequence: observationSequence
  });

  try {
    const result = await hostileCombat.attackTarget(threat.entity_id);
    if (result.success) {
      combatEngagement = {
        target_id: threat.entity_id,
        target_name: threat.name || "unknown",
        started_at: Date.now(),
        last_hostile_seen_at: Date.now(),
        phase: "engaging"
      };
      recordEvent("combat_engagement_started", {
        target_id: threat.entity_id,
        target_name: threat.name || "unknown",
        weapon: result.held_item || null,
        observation_sequence: observationSequence
      });
    }
    recordEvent(result.success ? "hostile_defense_completed" : "hostile_defense_rejected", {
      ...result,
      observation_sequence: observationSequence
    });
    return result;
  } catch (error) {
    const result = {
      success: false,
      reason: "hostile_defense_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("hostile_defense_failed", {
      ...result,
      observation_sequence: observationSequence
    });
    return result;
  } finally {
    worldActionBusy = false;
    if (canResumeNavigation()) {
      try {
        navigator.start("neural_hostile_defense_finished");
        const currentThreat = lastObservation && lastObservation.navigation
          ? lastObservation.navigation.nearest_hostile
          : null;
        if (currentThreat && Number(currentThreat.distance) <= HOSTILE_EVADE_DISTANCE) {
          navigator.suspendForThreat(currentThreat);
        }
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after hostile defense:", error.message);
      }
    }
  }
}

async function runEntityInteraction(entityIndex, observationSequence) {
  if (
    !bot || !bot.entity || !lastObservation ||
    !Array.isArray(lastObservation.nearby_entities) ||
    worldActionBusy || shuttingDown ||
    (interactability && interactability.observe().window.is_open)
  ) {
    return { success: false, reason: "entity_interaction_unavailable" };
  }
  const target = lastObservation.nearby_entities[entityIndex];
  if (!target || target.interactable !== true || !Number.isInteger(target.entity_id)) {
    const result = { success: false, reason: "entity_target_not_allowlisted" };
    recordEvent("entity_interaction_rejected", { entity_index: entityIndex, ...result });
    return result;
  }
  const threat = lastObservation.navigation && lastObservation.navigation.nearest_hostile;
  if (shouldEvadeThreat(lastObservation, threat)) {
    const result = { success: false, reason: "hostile_nearby" };
    recordEvent("entity_interaction_rejected", {
      entity_index: entityIndex,
      entity_name: target.name,
      ...result
    });
    return result;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("neural_entity_interaction");
  recordEvent("entity_interaction_started", {
    entity_index: entityIndex,
    entity_id: target.entity_id,
    entity_name: target.name,
    observation_sequence: observationSequence
  });
  try {
    const result = await activateSafeEntity(bot, target.entity_id);
    recordEvent(result.success ? "entity_interaction_completed" : "entity_interaction_rejected", {
      entity_index: entityIndex,
      ...result
    });
    return result;
  } catch (error) {
    const result = {
      success: false,
      reason: "entity_interaction_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("entity_interaction_failed", { entity_index: entityIndex, ...result });
    return result;
  } finally {
    worldActionBusy = false;
    const interactionState = interactability ? interactability.observe() : null;
    const windowOpen = Boolean(interactionState && interactionState.window && interactionState.window.is_open);
    if (canResumeNavigation(windowOpen)) {
      try {
        navigator.start("neural_entity_interaction_finished");
      } catch (error) {
        console.warn("[MINEBRAIN PLANNER] Could not resume after entity interaction:", error.message);
      }
    }
  }
}

async function runEatFoodAction(observationSequence, trigger = "neural_policy") {
  if (!bot || !bot.entity || !bot.inventory || worldActionBusy || shuttingDown) {
    return { success: false, reason: "eating_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }
  if (!Number.isFinite(Number(bot.food)) || Number(bot.food) > 15) {
    return { success: false, reason: "hunger_not_low_enough" };
  }
  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
    return { success: false, reason: "hostile_nearby" };
  }

  const items = typeof bot.inventory.items === "function" ? bot.inventory.items() : [];
  const food = (Array.isArray(items) ? items : [])
    .filter(item => item && FOOD_ITEM_NAMES.has(item.name) && Number(item.count) > 0)
    .sort((a, b) => FOOD_PRIORITY.indexOf(a.name) - FOOD_PRIORITY.indexOf(b.name))[0];
  if (!food) return { success: false, reason: "no_known_food_available" };
  if (typeof bot.consume !== "function" || typeof bot.equip !== "function") {
    return { success: false, reason: "consume_api_unavailable" };
  }

  const previousFood = Number(bot.food);
  const previousHeld = bot.heldItem || null;
  const itemName = food.name;
  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls();
  if (navigator) navigator.stop("neural_eat_food");
  recordEvent("eating_started", {
    item_name: itemName,
    hunger_before: previousFood,
    trigger,
    observation_sequence: observationSequence
  });
  try {
    await bot.equip(food, "hand");
    await bot.consume();
    if (typeof bot.waitForTicks === "function") await bot.waitForTicks(2);
    const result = {
      success: Number(bot.food) > previousFood,
      item_name: itemName,
      hunger_before: previousFood,
      hunger_after: Number(bot.food),
      reason: Number(bot.food) > previousFood ? "food_consumed" : "hunger_increase_not_observed"
    };
    recordEvent(result.success ? "eating_completed" : "eating_unverified", result);
    return result;
  } catch (error) {
    const result = {
      success: false,
      item_name: itemName,
      reason: "eating_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("eating_failed", result);
    return result;
  } finally {
    try {
      if (previousHeld) {
        const restore = (typeof bot.inventory.items === "function" ? bot.inventory.items() : [])
          .find(item => item && item.slot === previousHeld.slot && item.type === previousHeld.type);
        if (restore) await bot.equip(restore, "hand");
      } else if (bot.heldItem && typeof bot.unequip === "function") {
        await bot.unequip("hand");
      }
    } catch (error) {
      recordEvent("held_item_restore_failed", {
        reason: "after_eating",
        message: error && error.message ? error.message : String(error)
      });
    }
    worldActionBusy = false;
    if (canResumeNavigation()) {
      try { navigator.start("neural_eat_food_finished"); } catch {}
    }
  }
}

async function runCuriosityExperiment(observationSequence, trigger = "neural_policy") {
  if (
    !curiosity || !bot || !bot.entity || worldActionBusy || userPaused ||
    curiosityExperimentBusy || shuttingDown
  ) {
    return { success: false, reason: "curiosity_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }
  const question = curiosity.chooseQuestion();
  if (!question) {
    return { success: false, reason: "no_open_question" };
  }

  curiosityExperimentBusy = true;
  recordEvent("curiosity_question_selected", {
    trigger,
    question_id: question.id,
    kind: question.kind,
    subject: question.subject,
    question: question.question
  });
  recordEvent("curiosity_experiment_started", {
    trigger,
    question_id: question.id,
    experiment: question.kind,
    observation_sequence: observationSequence
  });

  let result = { success: false, reason: "no_safe_experiment_available" };
  try {
    if (question.kind === "entity" && lastObservation) {
      const index = lastObservation.nearby_entities.findIndex(entity =>
        entity && entity.interactable === true && entity.name === question.subject
      );
      if (index >= 0) result = await runEntityInteraction(index, observationSequence);
    } else if (question.kind === "block" && lastObservation) {
      const candidate = lastObservation.interaction.candidates.find(entry =>
        entry && entry.block_name === question.subject &&
        entry.available_operation === "activate_block" &&
        entry.implemented === true
      );
      if (candidate) {
        result = await runInteractionAction({
          name: "activate_block",
          activate_target_index: candidate.index
        }, null, observationSequence) || result;
      } else {
        const openable = lastObservation.interaction.candidates.find(entry =>
          entry && entry.block_name === question.subject &&
          [
            "open_container",
            "open_block",
            "open_furnace",
            "open_anvil",
            "open_enchantment_table"
          ].includes(entry.available_operation) &&
          entry.implemented === true
        );
        if (openable) {
          const opened = await runInteractionAction({
            name: "open_interactable",
            target_index: openable.index
          }, null, observationSequence) || result;

          const openWindow = interactability ? interactability.observe().window : null;
          if (opened.success && openWindow && openWindow.is_open) {
            const visibleItems = (Array.isArray(openWindow.slots) ? openWindow.slots : [])
              .filter(slot => slot && slot.item && typeof slot.item.name === "string")
              .slice(0, 12)
              .map(slot => ({
                slot: slot.slot,
                name: slot.item.name,
                count: Number(slot.item.count) || 0
              }));
            const closeResult = await runInteractionAction({
              name: "window_close"
            }, null, observationSequence);
            result = {
              success: Boolean(closeResult && closeResult.success),
              answered: false,
              terminal: !(closeResult && closeResult.success),
              reason: closeResult && closeResult.success
                ? "workstation_opened_inspected_and_closed"
                : "workstation_window_close_failed",
              evidence: {
                block_name: question.subject,
                window_type: openWindow.window_type || null,
                slot_count: openWindow.slot_count || 0,
                visible_items: visibleItems,
                closed_successfully: Boolean(closeResult && closeResult.success)
              }
            };
          } else {
            result = opened;
          }
        } else if (blockAutonomy && typeof blockAutonomy.chooseDecisionForBlockName === "function") {
          const blockDecision = blockAutonomy.chooseDecisionForBlockName(question.subject);
          if (blockDecision.action === "break") {
            result = await runAutonomousBlockCycle("curiosity_experiment", blockDecision);
          }
        }
      }
    } else if (question.kind === "item") {
      const decision = craftingAutonomy
        ? craftingAutonomy.chooseDecisionForInputItem(question.subject)
        : { action: "idle", reason: "crafting_unavailable" };
      if (decision.action === "craft") {
        result = await runCraftingCycle("curiosity_experiment", decision);
      } else {
        result = { success: false, reason: decision.reason || "no_related_recipe_available" };
      }
    } else if (question.kind === "environment_pattern") {
      if (activeCuriosityProbe) {
        result = {
          success: false,
          answered: false,
          terminal: false,
          reason: "another_experiment_probe_is_active"
        };
      } else {
        const previousTarget = navigator ? navigator.target : null;
        const alreadyNavigating = Boolean(navigator && navigator.isControlling());
        const selected = alreadyNavigating
          ? true
          : Boolean(navigator && navigator.start("curiosity_environment_pattern"));
        if (selected) {
          activeCuriosityProbe = {
            question_id: question.id,
            subject: question.subject,
            target: navigator ? navigator.target : null
          };
        }
        result = {
          success: Boolean(selected),
          answered: false,
          terminal: !selected,
          reason: selected
            ? alreadyNavigating
              ? "existing_exploration_route_attached_as_probe"
              : "exploration_probe_started_evidence_pending"
            : "navigator_unavailable",
          evidence: {
            previous_target: previousTarget,
            selected_target: navigator ? navigator.target : null,
            already_navigating: alreadyNavigating,
            interpretation: "A route and its arrival observations gather evidence; they do not prove a causal explanation."
          }
        };
      }
    }
  } catch (error) {
    result = {
      success: false,
      reason: "curiosity_experiment_failed",
      message: error && error.message ? error.message : String(error)
    };
  }

  try {
    const recorded = curiosity.recordQuestionResult(question.id, {
      success: result.success === true,
      answered: result.answered === true,
      terminal: result.terminal !== false,
      reason: result.reason || "experiment_finished",
      evidence: {
        action_success: result.success === true,
        output: result.output || null,
        entity_name: result.entity_name || null,
        block_name: result.block_name || null,
        details: result.evidence || null
      }
    });
    recordEvent("curiosity_experiment_result", {
      trigger,
      question_id: question.id,
      success: result.success === true,
      answered: result.answered === true,
      reason: result.reason || "experiment_finished",
      evidence: result.evidence || null,
      attempts: recorded ? recorded.attempts : null,
      question_status: recorded ? recorded.status : "missing"
    });
    return result;
  } finally {
    curiosityExperimentBusy = false;
  }
}

function dispatchWorldAction(actionName, observationSequence, operation) {
  Promise.resolve()
    .then(operation)
    .then(result => {
      const success = Boolean(result && result.success);
      const reason = result && result.reason ? result.reason : null;
      recordEvent("neural_action_outcome", {
        source: "neural_policy",
        action_name: actionName,
        success,
        answered: result && result.answered === true,
        reason,
        observation_sequence: observationSequence
      });
      recordEvent("action_applied", {
        action_name: actionName,
        success,
        reason,
        observation_sequence: observationSequence
      });
    })
    .catch(error => {
      recordEvent("neural_action_outcome", {
        source: "neural_policy",
        action_name: actionName,
        success: false,
        reason: "action_failed",
        observation_sequence: observationSequence
      });
      recordEvent("action_failed", {
        action_name: actionName,
        observation_sequence: observationSequence,
        message: error && error.message ? error.message : String(error)
      });
    });
}

function applyAction(action, policy, observationSequence) {
  if (!bot || !bot.entity || shuttingDown) return;

  if (!isBotAlive(bot.health)) {
    recordEvent("control_override", {
      controller: "death",
      policy_action: action && typeof action.name === "string" ? action.name : null,
      observation_sequence: observationSequence,
      reason: "agent_dead"
    });
    return;
  }

  if (!action || typeof action.name !== "string") {
    console.warn("[BODY] Rejected malformed action from Python.");
    recordEvent("action_rejected", {
      action_name: null,
      observation_sequence: observationSequence,
      reason: "malformed_policy_action"
    });
    return;
  }

  if (userPaused) {
    recordEvent("control_override", {
      controller: "user_pause",
      policy_action: action.name,
      observation_sequence: observationSequence,
      reason: "user_paused"
    });
    return;
  }

  if (activeUserCommand !== null) {
    recordEvent("control_override", {
      controller: "manual_user_command",
      policy_action: action.name,
      observation_sequence: observationSequence,
      reason: "manual_command_active"
    });
    return;
  }

  if (INTERACTION_ACTION_SET.has(action.name)) {
    dispatchWorldAction(
      action.name,
      observationSequence,
      () => runInteractionAction(action, policy, observationSequence)
    );
    return;
  }

  const windowOpen = interactability && interactability.observe().window.is_open;
  const policyWorldActions = {
    craft_item: () => runCraftingCycle("neural_policy"),
    gather_resource: () => runAutonomousBlockCycle("neural_policy"),
    eat_food: () => runEatFoodAction(observationSequence),
    interact_entity: () => runEntityInteraction(action.entity_index, observationSequence),
    investigate: () => runCuriosityExperiment(observationSequence),
    attack_hostile: () => runHostileDefenseAction(observationSequence)
  };
  if (Object.prototype.hasOwnProperty.call(policyWorldActions, action.name)) {
    if (windowOpen || worldActionBusy) {
      recordEvent("action_rejected", {
        action_name: action.name,
        observation_sequence: observationSequence,
        reason: windowOpen ? "interaction_window_open" : "world_action_busy"
      });
      return;
    }
    dispatchWorldAction(action.name, observationSequence, policyWorldActions[action.name]);
    return;
  }

  const policyControls = ACTION_CONTROLS[action.name];
  if (!policyControls) {
    console.warn("[BODY] Rejected non-allowlisted action:", action.name);
    recordEvent("action_rejected", {
      action_name: action.name,
      observation_sequence: observationSequence,
      reason: "not_allowlisted"
    });
    return;
  }

  const rawDuration = Number(action.duration_ticks);
  if (!Number.isFinite(rawDuration)) {
    console.warn("[BODY] Rejected action with invalid duration.");
    recordEvent("action_rejected", {
      action_name: action.name,
      observation_sequence: observationSequence,
      reason: "invalid_action_duration"
    });
    return;
  }

  if (worldActionBusy) {
    recordEvent("control_override", {
      controller: "block_interaction",
      policy_action: action.name,
      observation_sequence: observationSequence,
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
      observation_sequence: observationSequence,
      reason: "window_must_be_closed_before_movement"
    });
    return;
  }

  if (navigator && navigator.isControlling()) {
    const interruptedTarget = navigator.target;
    navigator.stop("superseded_by_neural_policy");
    recordEvent("movement_controller_handoff", {
      from: "pathfinder",
      to: "neural_policy",
      policy_action: action.name,
      interrupted_target: interruptedTarget,
      reason: "policy_selected_a_direct_action"
    });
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
      observation_sequence: observationSequence,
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

  const movementOwner = safetyOverride ? "safety_override" : "neural_policy";
  const movementLease = movementAuthority
    ? movementAuthority.acquire(movementOwner, {
        policy_action: action.name,
        executed_action: executedActionName,
        observation_sequence: observationSequence
      })
    : null;
  if (movementAuthority && !movementLease) {
    recordEvent("movement_action_rejected", {
      policy_action: action.name,
      executed_action: executedActionName,
      active_controller: movementAuthority.snapshot(),
      observation_sequence: observationSequence,
      reason: "movement_control_not_granted"
    });
    return;
  }
  activeMovementLease = movementLease;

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
  if (!bot || !bot.entity || !bot.entity.position || !isBotAlive(bot.health)) return null;

  const position = bot.entity.position;
  const blockBelow = bot.blockAt(position.offset(0, -1, 0));
  const velocity = bot.entity.velocity || { x: 0, y: 0, z: 0 };

  const nearbyEntitiesAll = Object.values(bot.entities)
    .filter(entity => {
      if (!entity || entity === bot.entity || !entity.position) return false;
      return entity.position.distanceTo(position) <= 8;
    })
    .map(entity => {
      const registryEntity = bot.registry && bot.registry.entitiesByName
        ? bot.registry.entitiesByName[entity.name]
        : null;
      const distance = entity.position.distanceTo(position);
      return {
        entity_id: entity.id,
        entity_type_id: registryEntity && Number.isInteger(registryEntity.id)
          ? registryEntity.id
          : 0,
        name: entity.name || "unknown",
        username: entity.username || null,
        type: entity.type || "unknown",
        hostile: isHostileEntity(entity, bot.entity),
        aggressive: isEntityAggressive(entity, bot.entity),
        attackable_hostile: isAttackableHostileEntity(entity, bot.entity),
        interactable: isSafeInteractableEntity(entity) &&
          distance <= 4.5 &&
          (typeof bot.canSeeEntity !== "function" || bot.canSeeEntity(entity)),
        position: {
          x: Number(entity.position.x.toFixed(2)),
          y: Number(entity.position.y.toFixed(2)),
          z: Number(entity.position.z.toFixed(2))
        },
        distance: Number(distance.toFixed(2))
      };
    })
    .sort((a, b) => a.distance - b.distance);
  const hostiles = nearbyEntitiesAll.filter(entity => entity.hostile);
  const attackableHostiles = nearbyEntitiesAll.filter(entity => entity.attackable_hostile);
  const nearbyEntities = nearbyEntitiesAll.slice(0, 8);
  const navigation = scanNavigation(bot);
  navigation.hostile_count = hostiles.length;
  navigation.nearest_hostile = hostiles.length > 0 ? hostiles[0] : null;
  navigation.attackable_hostile_count = attackableHostiles.length;
  navigation.nearest_attackable_hostile = attackableHostiles.length > 0
    ? attackableHostiles[0]
    : null;
  navigation.pathfinder_active = Boolean(navigator && navigator.isControlling());
  navigation.movement_controller = movementAuthority ? movementAuthority.snapshot() : null;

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
    combat: combatEngagement
      ? {
          active: true,
          phase: combatEngagement.phase,
          target_id: combatEngagement.target_id,
          target_name: combatEngagement.target_name,
          started_at: combatEngagement.started_at
        }
      : { active: false, phase: "idle" },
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
    curiosity: curiosity
      ? { ...curiosity.summary(), ...(curiosity.latest || {}) }
      : null,
    crafting: craftingAutonomy ? craftingAutonomy.availability() : { available: false },
    block_autonomy: blockAutonomy ? blockAutonomy.availability() : { available: false },
    navigation,
    nearby_entities: nearbyEntities
  };
}

function observe() {
  // Continue sensing while a bounded action runs so threats can interrupt digging.
  // Only policy requests are suppressed until the action outcome is recorded.
  const observation = getObservation();
  if (!observation) return;

  if (combatEngagement) {
    if (Number(observation.navigation.hostile_count) > 0) {
      combatEngagement.last_hostile_seen_at = Date.now();
    } else if (Date.now() - combatEngagement.last_hostile_seen_at >= 3000) {
      recordEvent("combat_engagement_ended", {
        target_id: combatEngagement.target_id,
        target_name: combatEngagement.target_name,
        reason: "no_hostiles_observed"
      });
      combatEngagement = null;
    }
  }
  observation.combat = combatEngagement
    ? {
        active: true,
        phase: combatEngagement.phase,
        target_id: combatEngagement.target_id,
        target_name: combatEngagement.target_name,
        started_at: combatEngagement.started_at
      }
    : { active: false, phase: "idle" };

  lastObservation = observation;

  const inventory = observation.inventory || createInventorySnapshot(bot);
  const signature = inventorySignature(inventory);
  if (signature !== lastInventorySignature) {
    recordEvent("inventory_snapshot", inventory);
    lastInventorySignature = signature;
  }

  if (navigator) {
    const threat = observation.navigation.nearest_hostile;
    const shouldYieldNavigation = Boolean(
      threat && (
        shouldEvadeThreat(observation, threat) ||
        (combatEngagement && combatEngagement.phase === "engaging")
      )
    );
    if (shouldYieldNavigation) {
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

    if (typeof navigator.checkProgress === "function") {
      const progress = navigator.checkProgress(Date.now());
      if (progress && progress.exhausted) {
        recordEvent("navigation_control_released_to_policy", {
          reason: "stuck_recovery_exhausted",
          target: navigator.target
        });
      }
    }
  }

  const movementState = {
    controller: movementAuthority ? movementAuthority.snapshot() : null,
    pathfinder_active: Boolean(navigator && navigator.isControlling()),
    navigation_target: navigator ? navigator.target : null,
    combat: observation.combat,
    hostile_count: observation.navigation.hostile_count,
    nearest_hostile: observation.navigation.nearest_hostile
  };
  const movementStateSignature = JSON.stringify(movementState);
  if (movementStateSignature !== lastMovementStateSignature) {
    lastMovementStateSignature = movementStateSignature;
    recordEvent("movement_control_state", movementState);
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
  if (shouldSendPolicyObservation(worldActionBusy, userPaused, activeUserCommand !== null)) {
    memory.send("observation", observation);
  }
}


function userCommandResourceCount(category) {
  const items = inventoryItems(bot);
  if (category === "wood") return countItems(items, name => isWoodStockItem(name));
  if (category === "stone") return countItems(items, name => isStoneStockItem(name));
  if (category === "terrain") return countItems(items, name => isTerrainStockItem(name));
  return 0;
}

function findNearestUserCommandResource(category) {
  if (
    !bot || !bot.entity || !bot.entity.position ||
    !blockAutonomy || typeof bot.findBlocks !== "function" ||
    typeof bot.blockAt !== "function"
  ) return null;

  const catalogCategory = category === "wood"
    ? "wood_raw"
    : category === "stone"
      ? "stone_raw"
      : "terrain";
  const allowedNames = new Set(
    [...blockAutonomy.catalog.entries()]
      .filter(([, definition]) => definition && definition.category === catalogCategory)
      .map(([name]) => name)
  );
  if (allowedNames.size === 0) return null;

  let positions = [];
  try {
    positions = bot.findBlocks({
      matching: block => Boolean(block && allowedNames.has(block.name)),
      maxDistance: 32,
      count: 64
    });
  } catch (error) {
    recordEvent("user_command_resource_scan_failed", {
      category,
      message: error && error.message ? error.message : String(error)
    });
    return null;
  }

  return (Array.isArray(positions) ? positions : [])
    .map(position => {
      const block = bot.blockAt(position);
      if (!block || !allowedNames.has(block.name) || block.diggable === false) return null;
      if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(block)) return null;
      const definition = blockAutonomy.catalog.get(block.name);
      if (!definition || definition.structural) return null;
      const distance = block.position.distanceTo(bot.entity.position);
      return { block, distance };
    })
    .filter(Boolean)
    .sort((a, b) => a.distance - b.distance)[0] || null;
}


function countKnownFood() {
  return countItems(inventoryItems(bot), name => FOOD_ITEM_NAMES.has(name));
}

function findNearestRipeBerryBush() {
  const result = findNearestRipeSweetBerryBush(bot, {
    maxDistance: 32,
    maxBlocks: 64
  });
  if (
    !result &&
    bot && bot.entity &&
    Date.now() - lastFoodSearchEmptyEventAt >= 30000
  ) {
    lastFoodSearchEmptyEventAt = Date.now();
    recordEvent("food_search_no_ripe_source", {
      source: "sweet_berry_bush",
      scan_distance: 32,
      reason: "no_visible_ripe_bush_in_scan"
    });
  }
  return result;
}

async function runManualFoodSearchStep() {
  const command = activeUserCommand;
  if (
    !command || command.type !== "find_food" || userPaused ||
    !bot || !bot.entity || worldActionBusy || shuttingDown ||
    (Number.isFinite(Number(bot.health)) && Number(bot.health) <= 0)
  ) return;

  const currentCount = countKnownFood();
  const targetCount = Number.isFinite(Number(command.targetCount))
    ? Math.max(1, Math.min(16, Math.floor(Number(command.targetCount))))
    : 4;
  if (currentCount >= targetCount) {
    recordEvent("user_command_completed", {
      command: "find_food",
      food_count: currentCount,
      requested_count: targetCount
    });
    console.log("[MINEBRAIN COMMAND] Food goal complete:", currentCount);
    activeUserCommand = null;
    if (navigator) {
      try { navigator.start("user_food_search_complete"); } catch {}
    }
    return;
  }

  const threat = lastObservation && lastObservation.navigation
    ? lastObservation.navigation.nearest_hostile
    : null;
  if (shouldEvadeThreat(lastObservation, threat)) {
    recordEvent("food_search_paused", {
      reason: "hostile_nearby",
      hostile_name: threat.name || "unknown",
      distance: threat.distance
    });
    return;
  }

  const source = findNearestRipeBerryBush();
  if (!source) {
    command.searchAttempts = Math.max(0, Number(command.searchAttempts) || 0) + 1;
    if (command.searchAttempts >= 60) {
      recordEvent("food_search_limit_reached", {
        attempts: command.searchAttempts,
        max_attempts: 60,
        reason: "no_visible_ripe_sweet_berry_bush_found"
      });
      console.log("[MINEBRAIN COMMAND] Food search stopped: no ripe sweet-berry bush was found in the bounded search.");
      activeUserCommand = null;
      if (navigator) {
        try { navigator.start("food_search_limit_reached"); } catch {}
      }
      return;
    }
    if (navigator && !navigator.isControlling()) {
      try { navigator.start("user_food_search"); } catch {}
    }
    return;
  }
  command.searchAttempts = 0;

  if (source.distance > 4.5) {
    const currentTarget = navigator && navigator.target;
    const sameTarget = currentTarget &&
      Math.abs(Number(currentTarget.x) - Number(source.block.position.x)) <= 2 &&
      Math.abs(Number(currentTarget.z) - Number(source.block.position.z)) <= 2;
    if (!sameTarget && navigator) {
      navigator.goTo(source.block.position, "user_food_source");
      recordEvent("food_search_navigation", {
        block_name: source.block.name,
        age: source.age,
        distance: Number(source.distance.toFixed(2))
      });
    }
    return;
  }

  if (typeof bot.activateBlock !== "function") {
    recordEvent("food_search_source_unavailable", {
      block_name: source.block.name,
      reason: "block_activation_unavailable"
    });
    return;
  }

  const before = countKnownFood();
  worldActionBusy = true;
  if (navigator) navigator.stop("user_food_harvest");
  recordEvent("food_harvest_started", {
    block_name: source.block.name,
    age: source.age,
    food_before: before
  });

  try {
    await bot.activateBlock(source.block);
    if (typeof bot.waitForTicks === "function") await bot.waitForTicks(5);
    if (!userPaused && !shuttingDown && typeof collectNearestItemDrop === "function") {
      await collectNearestItemDrop(bot, bot.entity.position, recordEvent, {
        maxDistance: 8
      });
    }
    const after = countKnownFood();
    recordEvent("food_harvest_result", {
      block_name: source.block.name,
      success: after > before,
      food_before: before,
      food_after: after,
      food_item: "sweet_berries"
    });
    if (after <= before) {
      console.log("[MINEBRAIN COMMAND] Activated a berry bush, but no food pickup was verified yet.");
    } else {
      console.log("[MINEBRAIN COMMAND] Collected sweet berries. Inventory food:", after);
    }
  } catch (error) {
    recordEvent("food_harvest_failed", {
      block_name: source.block.name,
      message: error && error.message ? error.message : String(error)
    });
  } finally {
    worldActionBusy = false;
    if (canResumeNavigation()) {
      try { navigator.start("user_food_harvest_finished"); } catch {}
    }
  }
}

async function runManualGatherStep() {
  const command = activeUserCommand;
  if (!command || userPaused || !bot || !bot.entity || worldActionBusy || shuttingDown ||
    (Number.isFinite(Number(bot.health)) && Number(bot.health) <= 0)) return;

  if (command.type === "find_food") {
    await runManualFoodSearchStep();
    return;
  }
  if (command.type !== "gather") return;

  const currentCount = userCommandResourceCount(command.category);
  if (currentCount >= command.requestedCount) {
    recordEvent("user_command_completed", {
      command: "gather",
      category: command.category,
      requested_count: command.requestedCount,
      inventory_count: currentCount
    });
    console.log("[MINEBRAIN COMMAND] Gather goal complete:", command.category, currentCount);
    activeUserCommand = null;
    if (navigator) {
      try { navigator.start("user_gather_complete"); } catch {}
    }
    return;
  }

  if (
    blockAutonomy &&
    Number.isFinite(Number(blockAutonomy.manualActionsCompleted)) &&
    Number(blockAutonomy.manualActionsCompleted) >=
      Number(blockAutonomy.maxUserCommandActions)
  ) {
    recordEvent("user_command_limit_reached", {
      command: "gather",
      category: command.category,
      manual_actions_completed: blockAutonomy.manualActionsCompleted,
      max_actions: blockAutonomy.maxUserCommandActions
    });
    console.log("[MINEBRAIN COMMAND] Gather command stopped at its bounded action limit.");
    activeUserCommand = null;
    if (navigator) {
      try { navigator.start("user_gather_action_limit"); } catch {}
    }
    return;
  }

  const nearest = findNearestUserCommandResource(command.category);
  if (!nearest) {
    command.searchAttempts = Math.max(0, Number(command.searchAttempts) || 0) + 1;
    if (command.searchAttempts >= 120) {
      recordEvent("user_command_search_limit_reached", {
        command: "gather",
        category: command.category,
        attempts: command.searchAttempts,
        max_attempts: 120
      });
      console.log("[MINEBRAIN COMMAND] Gather search stopped: no reachable resource was found.");
      activeUserCommand = null;
      if (navigator) {
        try { navigator.start("user_gather_search_limit"); } catch {}
      }
      return;
    }
    if (navigator && !navigator.isControlling()) {
      try { navigator.start("user_gather_search"); } catch {}
    }
    return;
  }
  command.searchAttempts = 0;

  const { block, distance } = nearest;
  if (distance > 6) {
    const currentTarget = navigator && navigator.target;
    const isSameTarget = currentTarget &&
      Math.abs(Number(currentTarget.x) - Number(block.position.x)) <= 2 &&
      Math.abs(Number(currentTarget.z) - Number(block.position.z)) <= 2;
    if (!isSameTarget && navigator) {
      navigator.goTo(block.position, "user_gather_resource");
      recordEvent("user_command_navigation", {
        category: command.category,
        block_name: block.name,
        distance: Number(distance.toFixed(2))
      });
    }
    return;
  }

  const decision = blockAutonomy.chooseDecisionForBlockName(block.name);
  if (!decision || decision.action !== "break") {
    recordEvent("user_command_resource_unavailable", {
      category: command.category,
      block_name: block.name,
      reason: decision && decision.reason ? decision.reason : "resource_not_gatherable"
    });
    return;
  }

  console.log("[MINEBRAIN COMMAND] Gathering", block.name, "|", currentCount,
    "/", command.requestedCount);
  await runAutonomousBlockCycle("user_command", decision);
}

function startCommandTimer() {
  if (commandTimer || shuttingDown) return;
  commandTimer = setInterval(() => {
    void runManualGatherStep().catch(error => {
      recordEvent("user_command_failed", {
        message: error && error.message ? error.message : String(error)
      });
    });
  }, 2500);
}

function showCommandStatus() {
  if (!bot || !bot.entity) {
    console.log("[MINEBRAIN STATUS] Bot is not spawned yet.");
    return;
  }
  const inventory = inventoryItems(bot);
  const itemCount = inventory.reduce((sum, item) =>
    sum + Math.max(0, Number(item && item.count) || 0), 0);
  console.log("[MINEBRAIN STATUS]", {
    health: bot.health,
    hunger: bot.food,
    position: {
      x: Number(bot.entity.position.x.toFixed(1)),
      y: Number(bot.entity.position.y.toFixed(1)),
      z: Number(bot.entity.position.z.toFixed(1))
    },
    inventory_stacks: inventory.length,
    inventory_items: itemCount,
    offhand: bot.inventory && bot.inventory.slots[45]
      ? bot.inventory.slots[45].name
      : null,
    paused: userPaused,
    movement_controller: movementAuthority ? movementAuthority.snapshot() : null,
    combat_engagement: combatEngagement ? { ...combatEngagement } : null,
    current_command: activeUserCommand
  });
}

function handleUserInstruction(input) {
  const command = parseUserInstruction(input);
  if (!command.ok) {
    console.log("[MINEBRAIN COMMAND] I don't recognize that command. Type help.");
    recordEvent("user_command_rejected", {
      input: String(input || "").slice(0, 160),
      reason: command.reason
    });
    return;
  }

  if (command.type === "help") {
    console.log(COMMAND_HELP);
    return;
  }
  if (command.type === "status") {
    showCommandStatus();
    return;
  }
  if (!bot || !bot.entity) {
    console.log("[MINEBRAIN COMMAND] Wait until MINEBRAIN has spawned.");
    return;
  }

  if (command.type === "stop") {
    userPaused = true;
    activeUserCommand = null;
    if (navigator) navigator.stop("user_command_stop");
    if (blockAutonomy && blockAutonomy.isDigging()) {
      blockAutonomy.cancelCurrentDig("user_pause");
    }
    if (blockInteraction && blockInteraction.isBusy()) {
      blockInteraction.cancelCurrentDig("user_pause");
    }
    clearControls();
    recordEvent("user_command_paused");
    console.log("[MINEBRAIN COMMAND] Paused. Type resume to continue.");
    return;
  }

  userPaused = false;
  recordEvent("user_command_received", { command });

  if (command.type === "resume" || command.type === "explore") {
    activeUserCommand = null;
    clearControls();
    try {
      if (worldActionBusy) {
        recordEvent("navigation_resume_deferred", { command: command.type });
        console.log("[MINEBRAIN COMMAND] Exploration will resume after the active action finishes.");
      } else {
        navigator.start(command.type === "resume" ? "user_resume" : "user_explore");
        console.log("[MINEBRAIN COMMAND] Exploration resumed.");
      }
    } catch (error) {
      console.warn("[MINEBRAIN COMMAND] Could not resume navigation:", error.message);
    }
    return;
  }

  if (command.type === "gather") {
    activeUserCommand = { ...command, searchAttempts: 0 };
    clearControls();
    if (blockAutonomy && typeof blockAutonomy.resetManualCommandBudget === "function") {
      blockAutonomy.resetManualCommandBudget();
    }
    if (navigator) navigator.stop("user_gather_command");
    console.log("[MINEBRAIN COMMAND] Gathering", command.category,
      "until inventory reaches", command.requestedCount, "items.");
    void runManualGatherStep();
    return;
  }

  if (command.type === "find_food") {
    activeUserCommand = { ...command, searchAttempts: 0 };
    clearControls();
    if (navigator) navigator.stop("user_food_search_command");
    console.log("[MINEBRAIN COMMAND] Searching for ripe sweet-berry bushes and food drops.");
    void runManualFoodSearchStep();
    return;
  }

  activeUserCommand = null;
  if (command.type === "craft") {
    void runCraftingCycle("user_command");
  } else if (command.type === "eat") {
    void runEatFoodAction(null, "user_command");
  } else if (command.type === "investigate") {
    void runCuriosityExperiment(null, "user_command");
  }
}

function startCommandInterface() {
  if (commandInterface || !process.stdin || process.stdin.isTTY !== true) return;
  commandInterface = readline.createInterface({
    input: process.stdin,
    output: process.stdout,
    terminal: true
  });
  console.log("\n[MINEBRAIN] Live command console ready. Type help for commands.");
  commandInterface.setPrompt("MINEBRAIN> ");
  commandInterface.prompt();
  commandInterface.on("line", line => {
    try {
      handleUserInstruction(line);
    } catch (error) {
      console.error("[MINEBRAIN COMMAND] Command failed:", error.message);
      recordEvent("user_command_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
    commandInterface.prompt();
  });
}

function startSurvivalSupervisor() {
  if (survivalTimer || shuttingDown) return;
  if (!SURVIVAL_FALLBACK_ENABLED) {
    if (!survivalFallbackNoticeLogged) {
      survivalFallbackNoticeLogged = true;
      console.log(
        "[MINEBRAIN SURVIVAL] Automatic eating fallback is disabled; " +
        "the neural policy owns eating decisions. Set " +
        "MINEBRAIN_SURVIVAL_FALLBACK=true to opt into the legacy fallback."
      );
    }
    return;
  }
  survivalTimer = setInterval(() => {
    if (
      !bot || !bot.entity || worldActionBusy || userPaused ||
      (Number.isFinite(Number(bot.health)) && Number(bot.health) <= 0) ||
      !Number.isFinite(Number(bot.food)) || Number(bot.food) > 8 ||
      Date.now() - lastSurvivalEatAt < 4000
    ) return;

    const availableFood = inventoryItems(bot).some(item =>
      item && FOOD_ITEM_NAMES.has(item.name) && Number(item.count) > 0
    );
    if (!availableFood) {
      if (Date.now() - lastSurvivalWarningAt >= 30000) {
        lastSurvivalWarningAt = Date.now();
        recordEvent("survival_food_unavailable", {
          hunger: Number(bot.food),
          reason: "no_known_food_in_inventory"
        });
      }
      return;
    }

    lastSurvivalEatAt = Date.now();
    void runEatFoodAction(null, "survival_supervisor").then(result => {
      if (result && result.success) {
        recordEvent("survival_eating_completed", {
          item_name: result.item_name,
          hunger_after: result.hunger_after
        });
      }
    });
  }, 4000);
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
        maxActions: 12,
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
    if (!hostileCombat) {
      hostileCombat = createHostileCombat(bot, { recordEvent });
    }
    lastInventorySignature = null;

    if (!movementAuthority) {
      movementAuthority = createMovementAuthority({ recordEvent });
    }
    if (!navigator) {
      navigator = createGoalNavigator(bot, {
        recordEvent,
        hostileEntityNames: [...NAVIGATION_AVOID_ENTITY_NAMES],
        goalProvider: CURIOSITY_ENABLED ? curiosity.chooseGoal : null,
        onControlChange(change) {
          if (!movementAuthority || !change) return;
          if (change.active) {
            const lease = movementAuthority.acquire("pathfinder", {
              reason: change.reason || "navigation_active"
            });
            if (lease) {
              pathfinderMovementLease = lease;
              if (activeMovementLease) {
                if (actionTimer) clearTimeout(actionTimer);
                actionTimer = null;
                clearControls();
              }
            }
          } else {
            if (pathfinderMovementLease) {
              movementAuthority.release(
                pathfinderMovementLease,
                change.reason || "navigation_inactive"
              );
            }
            pathfinderMovementLease = null;
          }
        }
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
    startCommandInterface();
    startCommandTimer();
    startSurvivalSupervisor();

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
    if (survivalTimer) clearInterval(survivalTimer);
    survivalTimer = null;
    if (navigator) navigator.stop("death");
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("death");
    if (blockInteraction && blockInteraction.isBusy()) {
      blockInteraction.cancelCurrentDig("death");
    }
    if (blockTaskTimer) clearTimeout(blockTaskTimer);
    blockTaskTimer = null;
    if (actionTimer) clearTimeout(actionTimer);
    actionTimer = null;
    clearControls();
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
            if (userPaused) {
              navigator.stop("respawn_while_user_paused");
            } else {
              navigator.start("respawn");
              startBlockAutonomyLoop("respawn");
              startCuriositySystems("respawn");
              startSurvivalSupervisor();
            }
            if (!userPaused && activeUserCommand &&
              (activeUserCommand.type === "gather" || activeUserCommand.type === "find_food")) {
              void runManualGatherStep();
            }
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
    if (survivalTimer) clearInterval(survivalTimer);
    survivalTimer = null;
    if (commandTimer) clearInterval(commandTimer);
    commandTimer = null;
    if (commandInterface) commandInterface.close();
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("adapter_disconnected");
    if (blockInteraction && blockInteraction.isBusy()) {
      blockInteraction.cancelCurrentDig("adapter_disconnected");
    }
    if (blockTaskTimer) clearTimeout(blockTaskTimer);
    blockTaskTimer = null;
    if (observationTimer) clearInterval(observationTimer);
    if (actionTimer) clearTimeout(actionTimer);

    observationTimer = null;
    actionTimer = null;
    if (navigator) navigator.stop("adapter_disconnected");
    recordEvent("adapter_disconnected");
    dashboardTelemetry.close();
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
  if (survivalTimer) clearInterval(survivalTimer);
  survivalTimer = null;
  if (commandTimer) clearInterval(commandTimer);
  commandTimer = null;
  if (commandInterface) commandInterface.close();
  if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("shutdown");
  if (blockInteraction && blockInteraction.isBusy()) {
    blockInteraction.cancelCurrentDig("shutdown");
  }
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
