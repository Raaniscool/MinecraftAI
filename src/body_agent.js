"use strict";

const mineflayer = require("mineflayer");
const readline = require("node:readline");
const { parseUserInstruction, COMMAND_HELP } = require("./command_interface");
const { findNearestRipeSweetBerryBush } = require("./food_foraging");
const { createMemoryBridge } = require("./memory_bridge");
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
const { createInventorySnapshot, countFoodItems, inventorySignature, isFoodItem } = require("./inventory_perception");
const { createDashboardTelemetryClient } = require("./dashboard_telemetry");
const { formatBodyLog } = require("./body_log");
const { recordCommandFailure, clearCommandFailure } = require("./user_command_retry");
const { normalizeStatusEffect, readStatusEffects } = require("./status_effects");
const { readFluidEnvironment } = require("./environment_perception");
const { createInteractability, INTERACTION_ACTIONS } = require("./interactability");
const { toInteractabilityRequest } = require("./interaction_action_adapter");
const { createCraftingAutonomy } = require("./crafting_autonomy");
const {
  isInteractableEntity,
  activateEntity
} = require("./entity_interaction");
const { createEntityAttack, isAttackableEntity } = require("./entity_attack");
const { pathfinder } = require("mineflayer-pathfinder");
const { createGoalNavigator } = require("./goal_navigation");
const { createMovementAuthority } = require("./movement_authority");
const { createPolicyMovementFeedback } = require("./policy_movement_feedback");
const { LOOK_ACTIONS, executePolicyLookAction } = require("./policy_look_action");
const { canResumeNavigationAfterAction, isBotAlive, shouldSendPolicyObservation } = require("./navigation_lifecycle");
const { scanNavigation } = require("./navigation_sensors");
const {
  findPlaceableInventoryCandidates,
  findPlacementCandidates,
  placeSelectedBlock
} = require("./block_placement");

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
  sneak_forward: ["forward", "sneak"],
  sprint_forward: ["forward", "sprint"],
  sneak: ["sneak"],
  backward_jump: ["back", "jump"],
  sneak_backward: ["back", "sneak"],
  sneak_left: ["left", "sneak"],
  sneak_right: ["right", "sneak"],
  sprint_left: ["forward", "left", "sprint"],
  sprint_right: ["forward", "right", "sprint"],
  sprint_jump: ["forward", "sprint", "jump"],
  swim_up: ["jump"],
  swim_down: ["sneak"],
  look_left: [],
  look_right: [],
  look_up: [],
  look_down: []
};

const ACTION_INTERVAL_MS = 1000;
const CURIOSITY_INTERVAL_MS = 5000;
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
const recentDamageSources = [];
const DAMAGE_SOURCE_MEMORY_MS = 6000;
const DAMAGE_SOURCE_MEMORY_LIMIT = 8;
let observationTimer = null;
let actionTimer = null;
let lastObservation = null;
const policyObservationHistory = new Map();
let navigator = null;
let blockInteraction = null;
let blockAutonomy = null;
let curiosity = null;
let craftingAutonomy = null;
let interactability = null;
let entityAttack = null;
let movementAuthority = null;
let policyMovementFeedback = null;
let activeMovementLease = null;
let pathfinderMovementLease = null;
let lastMovementStateSignature = null;
const INTERACTION_ACTION_SET = new Set(INTERACTION_ACTIONS);
let lastInventorySignature = null;
let curiosityExperimentBusy = false;
let worldActionBusy = false;
let shuttingDown = false;
let lastCuriosityObservationAt = 0;
let userPaused = false;
let activeUserCommand = null;
let commandInterface = null;
let commandTimer = null;
let lastFoodSearchEmptyEventAt = 0;

function readRecentDamageSources(now = Date.now()) {
  while (
    recentDamageSources.length > 0 &&
    now - recentDamageSources[0].observed_at_ms > DAMAGE_SOURCE_MEMORY_MS
  ) {
    recentDamageSources.shift();
  }
  return recentDamageSources.map(source => ({
    name: source.name,
    entity_type_id: source.entity_type_id,
    type: source.type,
    username: source.username,
    observed_at_ms: source.observed_at_ms,
    age_ms: Math.max(0, now - source.observed_at_ms)
  }));
}

function readDeathEnvironmentSnapshot() {
  const fallback = lastObservation && lastObservation.environment
    ? { ...lastObservation.environment }
    : null;
  if (!bot || !bot.entity || !bot.entity.position) return fallback;

  try {
    const position = bot.entity.position;
    const blockBelow = bot.blockAt(position.offset(0, -1, 0));
    return {
      ...(fallback || {}),
      block_below: blockBelow
        ? blockBelow.name
        : (fallback ? fallback.block_below : null),
      block_below_type_id: blockBelow && Number.isInteger(blockBelow.type)
        ? blockBelow.type
        : (fallback ? fallback.block_below_type_id : null),
      dimension: bot.game ? bot.game.dimension : (fallback ? fallback.dimension : null),
      time_of_day: bot.time && Number.isFinite(Number(bot.time.timeOfDay))
        ? Number(bot.time.timeOfDay)
        : (fallback ? fallback.time_of_day : null),
      day: bot.time && Number.isFinite(Number(bot.time.day))
        ? Number(bot.time.day)
        : (fallback ? fallback.day : null),
      is_day: bot.time && typeof bot.time.isDay === "boolean"
        ? bot.time.isDay
        : (fallback ? fallback.is_day : null),
      weather: bot.isRaining ? "rain" : "clear",
      ...readFluidEnvironment(bot)
    };
  } catch {
    return fallback;
  }
}

function recordEvent(eventType, details = {}) {
  const event = {
    ...details,
    event_type: eventType,
    timestamp: new Date().toISOString()
  };

  const bodyLogLine = formatBodyLog(eventType, details);
  if (bodyLogLine) console.log(bodyLogLine);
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

function clearControls(reason = "controls_cleared") {
  if (policyMovementFeedback) policyMovementFeedback.endAction(reason);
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

    }
  } catch (error) {
    recordEvent("curiosity_observation_failed", {
      trigger,
      message: error && error.message ? error.message : String(error)
    });
  }
}

async function runCraftingCycle(trigger = "neural_policy", plannedDecision = null) {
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


  const decision = plannedDecision || (trigger === "user_command" ? craftingAutonomy.chooseDecision() : null);
  if (!decision) return { success: false, action: "idle", reason: "neural_recipe_target_required" };
  if (decision.action === "idle") {
    const result = await craftingAutonomy.runCycle(trigger, decision);
    recordEvent("crafting_cycle_finished", result);
    return result;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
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
  }
}
async function runAutonomousBlockCycle(trigger = "neural_policy", plannedDecision = null) {
  if (
    !bot || !bot.entity || !blockAutonomy || worldActionBusy || shuttingDown || userPaused ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) return { success: false, action: "idle", reason: "gathering_unavailable" };
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, action: "idle", reason: "interaction_window_open" };
  }

  const decision = plannedDecision || (trigger === "user_command" ? blockAutonomy.chooseDecision() : null);
  if (!decision) return { success: false, action: "idle", reason: "neural_resource_target_required" };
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
  clearControls("policy_world_action");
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
  }
}
function matchesItemIdentity(expected, actual) {
  if (expected === null || expected === undefined) return !actual;
  return Boolean(
    expected &&
    actual &&
    expected.name === actual.name &&
    Number(expected.type) === Number(actual.type)
  );
}

async function runInteractionAction(action, policy, observationSequence, observationSnapshot) {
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


  const executionAction = { ...action };
  const inventoryObservation = observationSnapshot && observationSnapshot.inventory;
  const inventorySlots = inventoryObservation && Array.isArray(inventoryObservation.slots)
    ? inventoryObservation.slots
    : [];
  if (action.name === "inventory_equip") {
    const observedSlot = inventorySlots.find(entry => entry && entry.slot === action.inventory_slot);
    const currentItem = bot.inventory && Array.isArray(bot.inventory.slots)
      ? bot.inventory.slots[action.inventory_slot]
      : null;
    if (!observedSlot || !matchesItemIdentity(observedSlot.item, currentItem)) {
      return { success: false, reason: "inventory_slot_changed_since_policy_observation" };
    }
  } else if (action.name === "inventory_unequip") {
    const equipmentKeys = ["main_hand", "helmet", "chestplate", "leggings", "boots", "offhand"];
    const equipmentKey = equipmentKeys[action.equipment_destination];
    const expectedItem = equipmentKey && inventoryObservation &&
      inventoryObservation.equipment
      ? inventoryObservation.equipment[equipmentKey]
      : undefined;
    const currentEquipment = createInventorySnapshot(bot).equipment;
    if (!equipmentKey || !matchesItemIdentity(expectedItem, currentEquipment[equipmentKey])) {
      return { success: false, reason: "equipment_slot_changed_since_policy_observation" };
    }
  } else if (action.name === "window_click") {
    const windowObservation = observationSnapshot && observationSnapshot.interaction &&
      observationSnapshot.interaction.window;
    const sourceSlots = windowObservation && windowObservation.is_open
      ? windowObservation.slots
      : inventorySlots;
    const observedSlot = Array.isArray(sourceSlots)
      ? sourceSlots.find(entry => entry && entry.slot === action.window_slot)
      : null;
    const currentWindow = bot.currentWindow || bot.inventory;
    const currentItem = currentWindow && Array.isArray(currentWindow.slots)
      ? currentWindow.slots[action.window_slot]
      : null;
    if (!observedSlot || !matchesItemIdentity(observedSlot.item, currentItem)) {
      return { success: false, reason: "window_slot_changed_since_policy_observation" };
    }
  }
  if (action.name === "open_interactable") {
    const candidate = observationSnapshot && observationSnapshot.interaction &&
      Array.isArray(observationSnapshot.interaction.candidates)
      ? observationSnapshot.interaction.candidates[action.target_index]
      : null;
    if (!candidate || !candidate.position) {
      return { success: false, reason: "selected_interactable_not_in_policy_observation" };
    }
    executionAction.position = candidate.position;
  } else if (action.name === "activate_block") {
    const candidate = observationSnapshot && observationSnapshot.interaction &&
      Array.isArray(observationSnapshot.interaction.candidates)
      ? observationSnapshot.interaction.candidates[action.activate_target_index]
      : null;
    if (!candidate || !candidate.position) {
      return { success: false, reason: "selected_block_not_in_policy_observation" };
    }
    executionAction.position = candidate.position;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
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
    const interactionRequest = toInteractabilityRequest(executionAction);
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
  }
}

async function runPlaceBlockAction(
  observationSequence,
  placementIndex,
  inventorySlot,
  observationSnapshot
) {
  if (
    !bot || !bot.entity || !bot.inventory ||
    worldActionBusy || shuttingDown || userPaused ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) {
    return { success: false, reason: "block_placement_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }

  const placementObservation = observationSnapshot && observationSnapshot.placement;
  const placementCandidates = placementObservation &&
    Array.isArray(placementObservation.candidates)
    ? placementObservation.candidates
    : [];
  const observedCandidate = placementCandidates[placementIndex];
  const observedInventoryCandidates = placementObservation &&
    Array.isArray(placementObservation.inventory_candidates)
    ? placementObservation.inventory_candidates
    : [];
  const observedInventoryCandidate = observedInventoryCandidates.find(entry =>
    entry && entry.slot === inventorySlot
  );
  const inventorySlots = observationSnapshot && observationSnapshot.inventory &&
    Array.isArray(observationSnapshot.inventory.slots)
    ? observationSnapshot.inventory.slots
    : [];
  const observedSlot = inventorySlots.find(entry => entry && entry.slot === inventorySlot);
  const currentItem = bot.inventory.slots[inventorySlot];

  if (
    !observedCandidate ||
    !observedInventoryCandidate ||
    !observedSlot ||
    !observedSlot.item ||
    !matchesItemIdentity(observedSlot.item, currentItem) ||
    observedSlot.item.name !== observedInventoryCandidate.item_name ||
    Number(observedSlot.item.count) <= 0
  ) {
    return { success: false, reason: "selected_placement_or_inventory_target_changed" };
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
  if (navigator) navigator.stop("neural_policy_place_block");
  recordEvent("block_placement_started", {
    observation_sequence: observationSequence,
    placement_index: placementIndex,
    inventory_slot: inventorySlot,
    item_name: observedSlot.item.name,
    target_position: observedCandidate.target_position,
    support_position: observedCandidate.support_position,
    face_vector: observedCandidate.face_vector
  });

  try {
    const result = await placeSelectedBlock(
      bot,
      inventorySlot,
      observedCandidate
    );
    recordEvent(
      result.success ? "block_placement_completed" : "block_placement_rejected",
      { ...result, observation_sequence: observationSequence, placement_index: placementIndex }
    );
    return result;
  } catch (error) {
    const result = {
      success: false,
      reason: "block_placement_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("block_placement_failed", {
      ...result,
      observation_sequence: observationSequence,
      placement_index: placementIndex,
      inventory_slot: inventorySlot
    });
    return result;
  } finally {
    worldActionBusy = false;
  }
}

async function runEntityAttackAction(observationSequence, entityIndex, observationSnapshot) {
  if (
    !bot || !bot.entity || !entityAttack ||
    worldActionBusy || shuttingDown ||
    (Number.isFinite(bot.health) && bot.health <= 0)
  ) {
    return { success: false, reason: "entity_attack_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }

  const target = observationSnapshot && Array.isArray(observationSnapshot.nearby_entities)
    ? observationSnapshot.nearby_entities[entityIndex]
    : null;
  if (!isAttackableEntity(target) || !Number.isInteger(target.entity_id)) {
    return { success: false, reason: "policy_selected_entity_unavailable" };
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
  if (navigator) navigator.stop("neural_policy_entity_attack");
  recordEvent("entity_attack_started", {
    target_id: target.entity_id,
    target_name: target.name || "unknown",
    distance: target.distance,
    observation_sequence: observationSequence
  });

  try {
    const result = await entityAttack.attackTarget(target.entity_id);
    recordEvent(
      result.success ? "entity_attack_completed" : "entity_attack_rejected",
      { ...result, observation_sequence: observationSequence }
    );
    return result;
  } catch (error) {
    const result = {
      success: false,
      reason: "entity_attack_failed",
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("entity_attack_failed", {
      ...result,
      observation_sequence: observationSequence
    });
    return result;
  } finally {
    worldActionBusy = false;
  }
}

async function runEntityInteraction(entityIndex, observationSequence, observationSnapshot) {
  if (
    !bot || !bot.entity || !observationSnapshot ||
    !Array.isArray(observationSnapshot.nearby_entities) ||
    worldActionBusy || shuttingDown ||
    (interactability && interactability.observe().window.is_open)
  ) {
    return { success: false, reason: "entity_interaction_unavailable" };
  }
  const target = observationSnapshot.nearby_entities[entityIndex];
  if (!target || target.interactable !== true || !Number.isInteger(target.entity_id)) {
    const result = { success: false, reason: "entity_target_not_allowlisted" };
    recordEvent("entity_interaction_rejected", { entity_index: entityIndex, ...result });
    return result;
  }

  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
  if (navigator) navigator.stop("neural_entity_interaction");
  recordEvent("entity_interaction_started", {
    entity_index: entityIndex,
    entity_id: target.entity_id,
    entity_name: target.name,
    observation_sequence: observationSequence
  });
  try {
    const result = await activateEntity(bot, target.entity_id);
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
  }
}

async function runEatFoodAction(
  observationSequence,
  trigger = "neural_policy",
  requestedSlot = null,
  expectedFoodName = null
) {
  if (!bot || !bot.entity || !bot.inventory || worldActionBusy || shuttingDown) {
    return { success: false, reason: "eating_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }
  const items = typeof bot.inventory.items === "function" ? bot.inventory.items() : [];
  const availableFoods = (Array.isArray(items) ? items : [])
    .filter(item => item && isFoodItem(item, bot.registry) && Number(item.count) > 0);
  const food = Number.isInteger(requestedSlot)
    ? availableFoods.find(item =>
        item.slot === requestedSlot &&
        (trigger === "user_command" || (
          typeof expectedFoodName === "string" &&
          item.name === expectedFoodName
        ))
      )
    : trigger === "user_command" ? availableFoods[0] : null;
  if (!food) return {
    success: false,
    reason: Number.isInteger(requestedSlot)
      ? "selected_food_slot_unavailable"
      : "neural_food_slot_required"
  };
  if (typeof bot.consume !== "function" || typeof bot.equip !== "function") {
    return { success: false, reason: "consume_api_unavailable" };
  }

  const previousFood = Number(bot.food);
  const itemName = food.name;
  worldActionBusy = true;
  if (actionTimer) clearTimeout(actionTimer);
  actionTimer = null;
  clearControls("policy_world_action");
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
    worldActionBusy = false;
  }
}

async function runCuriosityExperiment(
  observationSequence,
  trigger = "neural_policy",
  questionIndex = null,
  observationSnapshot = null
) {
  if (!curiosity || !bot || !bot.entity || worldActionBusy || userPaused ||
      curiosityExperimentBusy || shuttingDown) {
    return { success: false, reason: "curiosity_unavailable" };
  }
  if (interactability && interactability.observe().window.is_open) {
    return { success: false, reason: "interaction_window_open" };
  }
  const observedQuestions = observationSnapshot && observationSnapshot.curiosity &&
    Array.isArray(observationSnapshot.curiosity.questions)
    ? observationSnapshot.curiosity.questions
    : [];
  const question = Number.isInteger(questionIndex)
    ? observedQuestions[questionIndex]
    : trigger === "user_command"
      ? curiosity.chooseQuestion()
      : null;
  if (!question) return { success: false, reason: "policy_question_target_required" };

  curiosityExperimentBusy = true;
  try {
    recordEvent("curiosity_question_selected", {
      trigger,
      question_id: question.id,
      kind: question.kind,
      subject: question.subject,
      question: question.question,
      observation_sequence: observationSequence
    });
    recordEvent("curiosity_hypothesis_attended", {
      question_id: question.id,
      kind: question.kind,
      subject: question.subject,
      reason: "selected_by_neural_policy"
    });
    // Selecting a question records attention only. It must not count as an
    // experiment attempt or alter the question's evidence/status.
    return {
      success: true,
      answered: false,
      reason: "question_selected_for_policy_followup",
      question_id: question.id,
      attempts: Number(question.attempts) || 0
    };
  } finally {
    curiosityExperimentBusy = false;
  }
}

function dispatchWorldAction(actionName, observationSequence, operation) {
  // Keep the selected action visible in the compact body console.
  recordEvent("policy_action", {
    action_name: actionName,
    observation_sequence: observationSequence
  });
  // Record that the policy issued this action before waiting for its asynchronous
  // result. This matters if a death or disconnect event interrupts the operation.
  recordEvent("neural_action_attempted", {
    source: "neural_policy",
    action_name: actionName,
    attempted: true,
    observation_sequence: observationSequence
  });
  Promise.resolve()
    .then(operation)
    .then(result => {
      const success = Boolean(result && result.success);
      const reason = result && result.reason ? result.reason : null;
      recordEvent("neural_action_outcome", {
        source: "neural_policy",
        action_name: actionName,
        attempted: true,
        success,
        answered: result && result.answered === true,
        reason,
        observation_sequence: observationSequence
      });
      recordEvent("action_applied", {
        source: "neural_policy",
        action_name: actionName,
        policy_action_name: actionName,
        safety_overridden: false,
        attempted: true,
        success,
        reason,
        observation_sequence: observationSequence
      });
      policyObservationHistory.delete(observationSequence);
    })
    .catch(error => {
      recordEvent("neural_action_outcome", {
        source: "neural_policy",
        action_name: actionName,
        attempted: true,
        success: false,
        reason: "action_failed",
        observation_sequence: observationSequence
      });
      recordEvent("action_failed", {
        action_name: actionName,
        observation_sequence: observationSequence,
        message: error && error.message ? error.message : String(error)
      });
      policyObservationHistory.delete(observationSequence);
    });
}

function applyAction(action, policy, observationSequence) {
  if (!bot || !bot.entity || shuttingDown) return;

  if (!isBotAlive(bot.health)) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("agent_dead");
    recordEvent("control_override", {
      controller: "death",
      policy_action: action && typeof action.name === "string" ? action.name : null,
      observation_sequence: observationSequence,
      reason: "agent_dead"
    });
    return;
  }

  if (!action || typeof action.name !== "string") {
    if (policyMovementFeedback) policyMovementFeedback.endAction("malformed_policy_action");
    console.warn("[BODY] Rejected malformed action from Python.");
    recordEvent("action_rejected", {
      action_name: null,
      observation_sequence: observationSequence,
      reason: "malformed_policy_action"
    });
    return;
  }

  if (userPaused) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("user_paused");
    recordEvent("control_override", {
      controller: "user_pause",
      policy_action: action.name,
      observation_sequence: observationSequence,
      reason: "user_paused"
    });
    return;
  }

  const policyObservation = policyObservationHistory.get(observationSequence);
  if (!policyObservation) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("missing_policy_observation");
    recordEvent("action_rejected", {
      action_name: action.name,
      observation_sequence: observationSequence,
      reason: "policy_observation_snapshot_missing_or_expired"
    });
    return;
  }

  if (activeUserCommand !== null) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("manual_command_active");
    recordEvent("control_override", {
      controller: "manual_user_command",
      policy_action: action.name,
      observation_sequence: observationSequence,
      reason: "manual_command_active"
    });
    return;
  }

  if (INTERACTION_ACTION_SET.has(action.name)) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("policy_world_action");
    dispatchWorldAction(
      action.name,
      observationSequence,
      () => runInteractionAction(action, policy, observationSequence, policyObservation)
    );
    return;
  }

  const windowOpen = interactability && interactability.observe().window.is_open;
  const policyWorldActions = {
    craft_item: () => {
      const candidate = policyObservation.crafting &&
        Array.isArray(policyObservation.crafting.candidates)
        ? policyObservation.crafting.candidates[action.target_index]
        : null;
      const decision = craftingAutonomy && craftingAutonomy.decisionForCandidate(candidate);
      return runCraftingCycle("neural_policy", decision);
    },
    gather_resource: () => {
      const candidate = policyObservation.block_autonomy &&
        Array.isArray(policyObservation.block_autonomy.candidates)
        ? policyObservation.block_autonomy.candidates[action.target_index]
        : null;
      const decision = blockAutonomy && blockAutonomy.decisionForCandidate(candidate);
      return runAutonomousBlockCycle("neural_policy", decision);
    },
    place_block: () => runPlaceBlockAction(
      observationSequence,
      action.target_index,
      action.inventory_slot,
      policyObservation
    ),
    eat_food: () => {
      const slots = policyObservation.inventory && policyObservation.inventory.slots;
      const selectedSlot = Array.isArray(slots)
        ? slots.find(entry => entry && entry.slot === action.inventory_slot)
        : null;
      const expectedFoodName = selectedSlot && selectedSlot.item
        ? selectedSlot.item.name
        : null;
      return runEatFoodAction(
        observationSequence,
        "neural_policy",
        action.inventory_slot,
        expectedFoodName
      );
    },
    interact_entity: () => runEntityInteraction(action.entity_index, observationSequence, policyObservation),
    investigate: () => runCuriosityExperiment(observationSequence, "neural_policy", action.target_index, policyObservation),
    attack_entity: () => runEntityAttackAction(observationSequence, action.entity_index, policyObservation)
  };
  if (Object.prototype.hasOwnProperty.call(policyWorldActions, action.name)) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("policy_world_action");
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
    if (policyMovementFeedback) policyMovementFeedback.endAction("non_allowlisted_action");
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
    if (policyMovementFeedback) policyMovementFeedback.endAction("invalid_action_duration");
    console.warn("[BODY] Rejected action with invalid duration.");
    recordEvent("action_rejected", {
      action_name: action.name,
      observation_sequence: observationSequence,
      reason: "invalid_action_duration"
    });
    return;
  }

  if (worldActionBusy) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("world_action_busy");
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
    if (policyMovementFeedback) policyMovementFeedback.endAction("open_interaction_window");
    recordEvent("control_override", {
      controller: "open_interaction_window",
      policy_action: action.name,
      observation_sequence: observationSequence,
      reason: "window_must_be_closed_before_movement"
    });
    return;
  }

  if (navigator && navigator.isControlling()) {
    if (policyMovementFeedback) policyMovementFeedback.endAction("pathfinder_handoff");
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

  const executedActionName = action.name;
  const controlList = [...policyControls];
  const isLookAction = LOOK_ACTIONS.has(action.name);
  const durationTicks = Math.max(1, Math.min(20, Math.floor(rawDuration)));

  if (actionTimer) clearTimeout(actionTimer);
  clearControls();

  const movementOwner = "neural_policy";
  // Looking and idling do not control translation, so they must not reserve
  // the movement controller or block a real movement owner.
  const movementLease = movementAuthority && controlList.length > 0
    ? movementAuthority.acquire(movementOwner, {
        policy_action: action.name,
        executed_action: executedActionName,
        observation_sequence: observationSequence
      })
    : null;
  if (controlList.length > 0 && movementAuthority && !movementLease) {
    recordEvent("movement_action_rejected", {
      policy_action: action.name,
      executed_action: executedActionName,
      active_controller: movementAuthority.snapshot(),
      observation_sequence: observationSequence,
      reason: "movement_control_not_granted"
    });
    if (policyMovementFeedback) {
      policyMovementFeedback.endAction("movement_control_not_granted");
    }
    return;
  }
  activeMovementLease = movementLease;

  // The movement lease is granted, so the policy has now dispatched this
  // action. Record the attempt before applying controls so a partial control
  // failure cannot erase evidence that the policy tried to act.
  recordEvent("neural_action_attempted", {
    source: "neural_policy",
    action_name: executedActionName,
    attempted: true,
    observation_sequence: observationSequence
  });

  if (!policyMovementFeedback) {
    policyMovementFeedback = createPolicyMovementFeedback({ recordEvent });
  }
  policyMovementFeedback.beginAction(action.name, bot.entity.position, observationSequence);

  if (isLookAction) {
    // Treat the pending look as a bounded body operation so a second policy
    // action cannot race it and produce out-of-order camera movements.
    worldActionBusy = true;
    void executePolicyLookAction({
      bot,
      actionName: executedActionName,
      observationSequence,
      recordEvent
    }).finally(() => {
      worldActionBusy = false;
      policyObservationHistory.delete(observationSequence);
    });
    return;
  }

  try {
    for (const control of controlList) {
      bot.setControlState(control, true);
    }

    actionTimer = setTimeout(() => {
      clearControls();
      actionTimer = null;
    }, durationTicks * 50);
  } catch (error) {
    if (actionTimer) clearTimeout(actionTimer);
    actionTimer = null;
    clearControls("action_dispatch_failed");
    const failure = {
      source: "neural_policy",
      action_name: executedActionName,
      attempted: true,
      success: false,
      reason: "movement_control_dispatch_failed",
      observation_sequence: observationSequence,
      message: error && error.message ? error.message : String(error)
    };
    recordEvent("neural_action_outcome", failure);
    recordEvent("action_failed", {
      action_name: executedActionName,
      observation_sequence: observationSequence,
      ...failure
    });
    policyObservationHistory.delete(observationSequence);
    return;
  }

  recordEvent("policy_action", {
    action_name: executedActionName,
    duration_ticks: durationTicks,
    observation_sequence: observationSequence
  });

  recordEvent("action_applied", {
    source: "neural_policy",
    action_name: executedActionName,
    policy_action_name: action.name,
    safety_overridden: false,
    attempted: true,
    success: true,
    duration_ticks: durationTicks,
    observation_sequence: observationSequence
  });
  policyObservationHistory.delete(observationSequence);
}

function getObservation() {
  if (!bot || !bot.entity || !bot.entity.position || !isBotAlive(bot.health)) return null;

  const position = bot.entity.position;
  const blockBelow = bot.blockAt(position.offset(0, -1, 0));
  const velocity = bot.entity.velocity || { x: 0, y: 0, z: 0 };
  const fluidEnvironment = readFluidEnvironment(bot);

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
        interactable: isInteractableEntity(entity) &&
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
  const nearbyEntities = nearbyEntitiesAll.slice(0, 8);
  const recentDamageSourceSnapshot = readRecentDamageSources();
  const navigation = scanNavigation(bot);
  navigation.entity_count = nearbyEntitiesAll.length;
  navigation.nearest_entity = nearbyEntitiesAll.length > 0
    ? nearbyEntitiesAll[0]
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
    status_effects: readStatusEffects(bot.entity, bot.registry),
    recent_damage_sources: recentDamageSourceSnapshot,

    environment: {
      block_below: blockBelow ? blockBelow.name : null,
      block_below_type_id: blockBelow && Number.isInteger(blockBelow.type)
        ? blockBelow.type
        : null,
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
      weather: bot.isRaining ? "rain" : "clear",
      ...fluidEnvironment
    },

    inventory: createInventorySnapshot(bot),
    placement: {
      candidates: findPlacementCandidates(bot),
      inventory_candidates: findPlaceableInventoryCandidates(bot)
    },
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
    crafting: craftingAutonomy
      ? { available: true, candidates: craftingAutonomy.candidates() }
      : { available: false, candidates: [] },
    block_autonomy: blockAutonomy
      ? { available: true, candidates: blockAutonomy.candidates() }
      : { available: false, candidates: [] },
    navigation,
    nearby_entities: nearbyEntities
  };
}

function observe() {
  if (curiosity && Date.now() - lastCuriosityObservationAt >= CURIOSITY_INTERVAL_MS) {
    lastCuriosityObservationAt = Date.now();
    runCuriosityObservation("sensor_cycle");
  }
  // Continue sensing while a bounded action runs. Policy requests pause until its result is recorded.
  const observation = getObservation();
  if (!observation) return;

  lastObservation = observation;
  if (policyMovementFeedback) policyMovementFeedback.observe(bot.entity.position);

  const inventory = observation.inventory || createInventorySnapshot(bot);
  const signature = inventorySignature(inventory);
  if (signature !== lastInventorySignature) {
    recordEvent("inventory_snapshot", inventory);
    lastInventorySignature = signature;
  }

  if (navigator) {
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
    entity_count: observation.navigation.entity_count,
    nearest_entity: observation.navigation.nearest_entity
  };
  const movementStateSignature = JSON.stringify(movementState);
  if (movementStateSignature !== lastMovementStateSignature) {
    lastMovementStateSignature = movementStateSignature;
    recordEvent("movement_control_state", movementState);
  }

  // Full observation dumps require a separate, explicit opt-in. The normal
  // diagnostic workflow exports complete observations from SQLite instead of
  // printing one large JSON object every observation cycle.
  if (process.env.MINEBRAIN_BODY_LOG_OBSERVATIONS === "1") {
    console.log("[OBSERVATION]", JSON.stringify(observation));
  }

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
    const previousSequence = memory.lastSequence;
    const accepted = memory.send("observation", observation);
    const sentSequence = memory.lastSequence;
    if (accepted && sentSequence > previousSequence) {
      policyObservationHistory.set(sentSequence, observation);
      while (policyObservationHistory.size > 32) {
        const oldestSequence = policyObservationHistory.keys().next().value;
        policyObservationHistory.delete(oldestSequence);
      }
    }
  }
}


let lastObservationFailureAt = 0;
let lastObservationFailureMessage = "";

function observeSafely() {
  try {
    observe();
  } catch (error) {
    const message = error && error.message ? error.message : String(error);
    const now = Date.now();
    if (message !== lastObservationFailureMessage || now - lastObservationFailureAt >= 10000) {
      lastObservationFailureMessage = message;
      lastObservationFailureAt = now;
      console.error("[BODY] Observation cycle failed:", message);
      try {
        recordEvent("observation_failed", { message });
      } catch (recordError) {
        console.error("[BODY] Could not record observation failure:", recordError.message);
      }
    }
  }
}

function userCommandResourceCount(category) {
  const items = inventoryItems(bot);
  if (category === "wood") return countItems(items, name => isWoodStockItem(name));
  if (category === "stone") return countItems(items, name => isStoneStockItem(name));
  if (category === "terrain") return countItems(items, name => isTerrainStockItem(name));
  return 0;
}

function manualCommandTargetKey(block) {
  const position = block && block.position ? block.position : {};
  return [
    String(block && block.name || "unknown"),
    Math.floor(Number(position.x) || 0),
    Math.floor(Number(position.y) || 0),
    Math.floor(Number(position.z) || 0)
  ].join("@");
}

function stopManualUserCommand(command, reason, details = {}) {
  if (!command || activeUserCommand !== command) return false;
  activeUserCommand = null;
  try {
    if (navigator) navigator.stop(reason);
  } catch (error) {
    console.warn("[MINEBRAIN COMMAND] Could not stop command navigation:", error.message);
  }
  try {
    clearControls("manual_command_failed");
  } catch (error) {
    console.warn("[MINEBRAIN COMMAND] Could not clear controls after command stop:", error.message);
  }
  recordEvent("user_command_failed", {
    command: command.type || "unknown",
    ...details,
    reason
  });
  console.log("[MINEBRAIN COMMAND] Command stopped:", reason);
  return true;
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
      const definition = blockAutonomy.catalog.get(block.name);
      if (!definition || definition.structural) return null;

      const distance = block.position.distanceTo(bot.entity.position);
      const canDigNow = typeof bot.canDigBlock !== "function" || bot.canDigBlock(block);
      const canSeeNow = typeof bot.canSeeBlock !== "function" || bot.canSeeBlock(block);
      const requiresNavigation = distance > 6 || !canDigNow || !canSeeNow;

      // Long-range discovery only validates that a destination is a safe,
      // supported resource with a compatible tool. It deliberately defers
      // reachability and line-of-sight checks until the bot arrives nearby.
      const decision = blockAutonomy.chooseDecisionForBlockName(
        block.name,
        requiresNavigation
          ? {
              maxDistance: Math.min(64, Math.ceil(distance) + 1),
              allowLongRange: true,
              ignoreReachability: true,
              ignoreVisibility: true,
              count: 128,
              position: block.position
            }
          : { position: block.position }
      );
      if (!decision || decision.action !== "break") return null;
      return { block, distance, decision, requiresNavigation };
    })
    .filter(Boolean)
    .sort((a, b) => a.distance - b.distance)[0] || null;
}


function countKnownFood() {
  return countFoodItems(inventoryItems(bot), bot && bot.registry);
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
      navigator.stop("user_food_search_complete");
    }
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
        navigator.stop("food_search_limit_reached");
      }
      return;
    }
    return;
  }
  command.searchAttempts = 0;

  const sourceKey = manualCommandTargetKey(source.block);
  if (source.distance > 4.5) {
    const currentTarget = navigator && navigator.target;
    const sameTarget = currentTarget &&
      Math.abs(Number(currentTarget.x) - Number(source.block.position.x)) <= 2 &&
      Math.abs(Number(currentTarget.z) - Number(source.block.position.z)) <= 2;
    if (!sameTarget) {
      const attempt = recordCommandFailure(command, "navigation", sourceKey, 4);
      if (attempt.exhausted) {
        recordEvent("food_search_navigation_limit_reached", {
          block_name: source.block.name,
          attempts: attempt.attempts,
          max_attempts: attempt.maxAttempts
        });
        stopManualUserCommand(command, "food_search_navigation_failed", {
          block_name: source.block.name,
          attempts: attempt.attempts
        });
        return;
      }
      const started = Boolean(navigator && navigator.goTo(source.block.position, "user_food_source"));
      if (!started) {
        recordEvent("food_search_navigation_failed", {
          block_name: source.block.name,
          attempts: attempt.attempts,
          reason: "navigation_unavailable"
        });
        return;
      }
      recordEvent("food_search_navigation", {
        block_name: source.block.name,
        age: source.age,
        distance: Number(source.distance.toFixed(2)),
        attempt: attempt.attempts
      });
    }
    return;
  }
  clearCommandFailure(command, "navigation");

  if (typeof bot.activateBlock !== "function") {
    const attempt = recordCommandFailure(command, "harvest", sourceKey, 3);
    recordEvent("food_search_source_unavailable", {
      block_name: source.block.name,
      reason: "block_activation_unavailable",
      attempts: attempt.attempts
    });
    if (attempt.exhausted) {
      stopManualUserCommand(command, "food_source_unavailable", {
        block_name: source.block.name,
        attempts: attempt.attempts
      });
    }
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
    // A replacement command must not inherit the old food search's pickup.
    if (
      activeUserCommand === command &&
      !userPaused &&
      !shuttingDown &&
      typeof collectNearestItemDrop === "function"
    ) {
      await collectNearestItemDrop(bot, bot.entity.position, recordEvent, {
        maxDistance: 8,
        movementAuthority,
        movementReason: "manual_food_pickup",
        prepareMovement: () => Boolean(
          navigator &&
          typeof navigator.prepareMovementForItemPickup === "function" &&
          navigator.prepareMovementForItemPickup()
        ),
        shouldCancel: () => (
          activeUserCommand !== command ||
          userPaused ||
          shuttingDown ||
          !bot ||
          !bot.entity ||
          (Number.isFinite(Number(bot.health)) && Number(bot.health) <= 0)
        )
      });
    }
    if (activeUserCommand !== command || userPaused || shuttingDown) return;
    const after = countKnownFood();
    const harvested = after > before;
    recordEvent("food_harvest_result", {
      block_name: source.block.name,
      success: harvested,
      food_before: before,
      food_after: after,
      food_item: "sweet_berries"
    });
    if (harvested) {
      clearCommandFailure(command, "harvest");
      console.log("[MINEBRAIN COMMAND] Collected sweet berries. Inventory food:", after);
    } else {
      const attempt = recordCommandFailure(command, "harvest", sourceKey, 3);
      console.log("[MINEBRAIN COMMAND] Activated a berry bush, but no food pickup was verified yet.");
      if (attempt.exhausted) {
        stopManualUserCommand(command, "food_harvest_unverified", {
          block_name: source.block.name,
          attempts: attempt.attempts,
          food_before: before,
          food_after: after
        });
      }
    }
  } catch (error) {
    if (activeUserCommand === command && !userPaused && !shuttingDown) {
      const attempt = recordCommandFailure(command, "harvest", sourceKey, 3);
      recordEvent("food_harvest_failed", {
        block_name: source.block.name,
        attempts: attempt.attempts,
        message: error && error.message ? error.message : String(error)
      });
      if (attempt.exhausted) {
        stopManualUserCommand(command, "food_harvest_failed", {
          block_name: source.block.name,
          attempts: attempt.attempts
        });
      }
    } else {
      recordEvent("food_harvest_cancelled", { block_name: source.block.name });
    }
  } finally {
    worldActionBusy = false;
    if (canResumeNavigation()) {
      navigator.stop("user_food_harvest_finished");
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
      navigator.stop("user_gather_complete");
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
      navigator.stop("user_gather_action_limit");
    }
    return;
  }

  const nearest = findNearestUserCommandResource(command.category);
  if (!nearest) {
    command.searchAttempts = Math.max(0, Number(command.searchAttempts) || 0) + 1;
    if (command.searchAttempts >= 40) {
      recordEvent("user_command_search_limit_reached", {
        command: "gather",
        category: command.category,
        attempts: command.searchAttempts,
        max_attempts: 40,
        reason: "no_gatherable_resource_found"
      });
      stopManualUserCommand(command, "user_gather_search_limit", {
        category: command.category,
        attempts: command.searchAttempts
      });
      return;
    }
    return;
  }
  command.searchAttempts = 0;

  const { block, distance, decision, requiresNavigation } = nearest;
  const targetKey = manualCommandTargetKey(block);
  if (requiresNavigation || distance > 6) {
    const currentTarget = navigator && navigator.target;
    const isSameTarget = currentTarget &&
      Math.abs(Number(currentTarget.x) - Number(block.position.x)) <= 2 &&
      Math.abs(Number(currentTarget.z) - Number(block.position.z)) <= 2;
    if (!isSameTarget) {
      const attempt = recordCommandFailure(command, "navigation", targetKey, 4);
      if (attempt.exhausted) {
        recordEvent("user_command_navigation_limit_reached", {
          category: command.category,
          block_name: block.name,
          attempts: attempt.attempts,
          max_attempts: attempt.maxAttempts
        });
        stopManualUserCommand(command, "user_gather_navigation_failed", {
          category: command.category,
          block_name: block.name,
          attempts: attempt.attempts
        });
        return;
      }
      const started = Boolean(navigator && navigator.goTo(block.position, "user_gather_resource"));
      if (!started) {
        recordEvent("user_command_navigation_failed", {
          category: command.category,
          block_name: block.name,
          attempts: attempt.attempts,
          reason: "navigation_unavailable"
        });
        return;
      }
      recordEvent("user_command_navigation", {
        category: command.category,
        block_name: block.name,
        distance: Number(distance.toFixed(2)),
        attempt: attempt.attempts
      });
    }
    return;
  }
  clearCommandFailure(command, "navigation");

  if (!decision || decision.action !== "break") {
    const attempt = recordCommandFailure(command, "unavailable", targetKey, 3);
    recordEvent("user_command_resource_unavailable", {
      category: command.category,
      block_name: block.name,
      attempts: attempt.attempts,
      reason: decision && decision.reason ? decision.reason : "resource_not_gatherable"
    });
    if (attempt.exhausted) {
      stopManualUserCommand(command, "user_gather_resource_unavailable", {
        category: command.category,
        block_name: block.name,
        attempts: attempt.attempts
      });
    }
    return;
  }
  clearCommandFailure(command, "unavailable");

  console.log("[MINEBRAIN COMMAND] Gathering", block.name, "|", currentCount,
    "/", command.requestedCount);
  const result = await runAutonomousBlockCycle("user_command", decision);
  if (activeUserCommand !== command || userPaused || shuttingDown) return;
  if (result && result.success) {
    clearCommandFailure(command, "action");
    return;
  }
  const attempt = recordCommandFailure(command, "action", targetKey, 3);
  recordEvent("user_command_action_failed", {
    category: command.category,
    block_name: block.name,
    attempts: attempt.attempts,
    reason: result && result.reason ? result.reason : "gather_action_unverified"
  });
  if (attempt.exhausted) {
    stopManualUserCommand(command, "user_gather_action_failed", {
      category: command.category,
      block_name: block.name,
      attempts: attempt.attempts,
      action_reason: result && result.reason ? result.reason : "gather_action_unverified"
    });
  }
}

function startSafeUserCommand(commandName, operation) {
  if (typeof operation !== "function") {
    throw new TypeError("A user-command operation is required.");
  }
  const commandContext = activeUserCommand;
  Promise.resolve()
    .then(operation)
    .catch(error => {
      // A rejected manual command must not stay active and be retried by the
      // 2.5-second timer forever. Do not clear a newer command that replaced it.
      if (commandContext && activeUserCommand === commandContext) {
        activeUserCommand = null;
        try {
          if (navigator) navigator.stop("user_command_failed");
        } catch (stopError) {
          console.warn("[MINEBRAIN COMMAND] Could not stop failed command navigation:", stopError.message);
        }
        try {
          clearControls("manual_command_failed");
        } catch (clearError) {
          console.warn("[MINEBRAIN COMMAND] Could not clear controls after command failure:", clearError.message);
        }
      }
      recordEvent("user_command_failed", {
        command: commandName,
        message: error && error.message ? error.message : String(error)
      });
    });
}

function startCommandTimer() {
  if (commandTimer || shuttingDown) return;
  commandTimer = setInterval(() => {
    startSafeUserCommand(
      activeUserCommand && activeUserCommand.type ? activeUserCommand.type : "manual_gather",
      runManualGatherStep
    );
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
    clearControls("manual_pause");
    recordEvent("user_command_paused");
    console.log("[MINEBRAIN COMMAND] Paused. Type resume to continue.");
    return;
  }

  userPaused = false;
  recordEvent("user_command_received", { command });

  if (command.type === "resume" || command.type === "explore") {
    activeUserCommand = null;
    clearControls("manual_resume");
    try {
      if (worldActionBusy) {
        recordEvent("navigation_resume_deferred", { command: command.type });
        if (navigator) navigator.stop("neural_policy_resume_deferred");
        console.log("[MINEBRAIN COMMAND] Neural policy control will resume after the active action finishes.");
      } else {
        if (navigator) navigator.stop("neural_policy_resumed");
        console.log("[MINEBRAIN COMMAND] Neural policy control resumed. It will choose its next action.");
      }
    } catch (error) {
      console.warn("[MINEBRAIN COMMAND] Could not resume navigation:", error.message);
    }
    return;
  }

  if (command.type === "gather") {
    activeUserCommand = { ...command, searchAttempts: 0 };
    clearControls("manual_command_started");
    if (blockAutonomy && typeof blockAutonomy.resetManualCommandBudget === "function") {
      blockAutonomy.resetManualCommandBudget();
    }
    if (navigator) navigator.stop("user_gather_command");
    console.log("[MINEBRAIN COMMAND] Gathering", command.category,
      "until inventory reaches", command.requestedCount, "items.");
    startSafeUserCommand("gather", runManualGatherStep);
    return;
  }

  if (command.type === "find_food") {
    activeUserCommand = { ...command, searchAttempts: 0 };
    clearControls("manual_command_started");
    if (navigator) navigator.stop("user_food_search_command");
    console.log("[MINEBRAIN COMMAND] Searching for ripe sweet-berry bushes and food drops.");
    startSafeUserCommand("find_food", runManualGatherStep);
    return;
  }

  activeUserCommand = null;
  if (command.type === "craft") {
    startSafeUserCommand("craft", () => runCraftingCycle("user_command"));
  } else if (command.type === "eat") {
    startSafeUserCommand("eat", () => runEatFoodAction(null, "user_command"));
  } else if (command.type === "investigate") {
    startSafeUserCommand("investigate", () => runCuriosityExperiment(null, "user_command"));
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


function startBody() {
  memory.setActionHandler(applyAction);

  bot = mineflayer.createBot({
    host: process.env.MINEBRAIN_MC_HOST || "127.0.0.1",
    port: Number.parseInt(process.env.MINEBRAIN_MC_PORT, 10) || 25565,
    username: "MINEBRAIN",
    auth: "offline",
    version: "1.21.11"
  });
  bot.loadPlugin(pathfinder);

  bot.once("login", () => {
    recordEvent("logged_in");
  });

  bot.once("spawn", () => {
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
    if (!entityAttack) {
      entityAttack = createEntityAttack(bot, { recordEvent });
    }
    lastInventorySignature = null;

    if (!movementAuthority) {
      movementAuthority = createMovementAuthority({ recordEvent });
    }
    if (!navigator) {
      navigator = createGoalNavigator(bot, {
        recordEvent,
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
                clearControls("pathfinder_takeover");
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
    // The pathfinder remains idle until a concrete destination is explicitly supplied.

    previousHealth = Number.isFinite(bot.health) ? bot.health : null;
    previousFood = Number.isFinite(bot.food) ? bot.food : null;

    recordEvent("spawned", {
      position: {
        x: Number(bot.entity.position.x.toFixed(2)),
        y: Number(bot.entity.position.y.toFixed(2)),
        z: Number(bot.entity.position.z.toFixed(2))
      }
    });

    observeSafely();
    startCommandInterface();
    startCommandTimer();



    if (observationTimer) clearInterval(observationTimer);
    observationTimer = setInterval(observeSafely, ACTION_INTERVAL_MS);
  });

  bot.on("entityHurt", (entity, source) => {
    if (!bot || entity !== bot.entity || !source || !source.name) return;
    const registryEntity = bot.registry && bot.registry.entitiesByName
      ? bot.registry.entitiesByName[source.name]
      : null;
    const observedAt = Date.now();
    const sourceRecord = {
      name: String(source.name),
      entity_type_id: registryEntity && Number.isInteger(registryEntity.id)
        ? registryEntity.id
        : null,
      type: source.type || "unknown",
      username: source.username || null,
      observed_at_ms: observedAt
    };
    recentDamageSources.push(sourceRecord);
    while (recentDamageSources.length > DAMAGE_SOURCE_MEMORY_LIMIT) {
      recentDamageSources.shift();
    }
    recordEvent("damage_taken", {
      source_name: sourceRecord.name,
      source_type: sourceRecord.type,
      source_type_id: sourceRecord.entity_type_id
    });
  });

  bot.on("entityEffect", (entity, effect) => {
    if (!bot || entity !== bot.entity) return;
    const normalized = normalizeStatusEffect(effect, bot.registry);
    if (!normalized) return;
    recordEvent("status_effect_applied", {
      effect_name: normalized.name,
      effect_id: normalized.id,
      amplifier: normalized.amplifier,
      duration: normalized.duration
    });
  });

  bot.on("entityEffectEnd", (entity, effect) => {
    if (!bot || entity !== bot.entity) return;
    const normalized = normalizeStatusEffect(effect, bot.registry);
    if (!normalized) return;
    recordEvent("status_effect_ended", {
      effect_name: normalized.name,
      effect_id: normalized.id,
      amplifier: normalized.amplifier
    });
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
    const deathContext = {
      recent_damage_sources: readRecentDamageSources(),
      status_effects: readStatusEffects(bot.entity, bot.registry),
      environment: readDeathEnvironmentSnapshot()
    };
    recentDamageSources.length = 0;
    if (navigator) navigator.stop("death");
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("death");
    if (blockInteraction && blockInteraction.isBusy()) {
      blockInteraction.cancelCurrentDig("death");
    }
    if (actionTimer) clearTimeout(actionTimer);
    actionTimer = null;
    clearControls("death");
    recordEvent("death", { death_context: deathContext });
  });

  bot.on("respawn", () => {
    if (policyMovementFeedback) policyMovementFeedback.endAction("respawn");
    recentDamageSources.length = 0;
    previousNearbyEntityIds.clear();
    recordEvent("respawn");

    lastInventorySignature = null;
    if (navigator) {
      setTimeout(() => {
        if (!shuttingDown && bot && bot.entity) {
          try {
            if (userPaused) {
              navigator.stop("respawn_while_user_paused");
            }
            if (!userPaused && activeUserCommand &&
              (activeUserCommand.type === "gather" || activeUserCommand.type === "find_food")) {
              startSafeUserCommand(activeUserCommand.type, runManualGatherStep);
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
    recordEvent("adapter_error", { message: error.message });
  });

  bot.on("end", () => {
    if (policyMovementFeedback) policyMovementFeedback.endAction("adapter_disconnected");

    if (commandTimer) clearInterval(commandTimer);
    commandTimer = null;
    if (commandInterface) commandInterface.close();
    if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("adapter_disconnected");
    if (blockInteraction && blockInteraction.isBusy()) {
      blockInteraction.cancelCurrentDig("adapter_disconnected");
    }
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

  if (commandTimer) clearInterval(commandTimer);
  commandTimer = null;
  if (commandInterface) commandInterface.close();
  if (blockAutonomy && blockAutonomy.isDigging()) blockAutonomy.cancelCurrentDig("shutdown");
  if (blockInteraction && blockInteraction.isBusy()) {
    blockInteraction.cancelCurrentDig("shutdown");
  }
  if (observationTimer) clearInterval(observationTimer);
  if (actionTimer) clearTimeout(actionTimer);
  observationTimer = null;
  actionTimer = null;
  clearControls("shutdown");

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
