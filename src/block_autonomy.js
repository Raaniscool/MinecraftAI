"use strict";

const { Vec3 } = require("vec3");
const { goals: pathfinderGoals } = require("mineflayer-pathfinder");

const WOOD_TYPES = [
  "oak",
  "spruce",
  "birch",
  "jungle",
  "acacia",
  "dark_oak",
  "mangrove",
  "cherry",
  "pale_oak"
];

const WOOD_COMPONENT_SUFFIXES = [
  "log",
  "wood",
  "planks",
  "stairs",
  "slab",
  "fence",
  "fence_gate",
  "door",
  "trapdoor",
  "pressure_plate",
  "button",
  "sign",
  "wall_sign",
  "hanging_sign",
  "wall_hanging_sign",
  "leaves",
  "sapling"
];

const BAMBOO_BLOCKS = [
  "bamboo",
  "bamboo_block",
  "stripped_bamboo_block",
  "bamboo_planks",
  "bamboo_mosaic",
  "bamboo_mosaic_stairs",
  "bamboo_mosaic_slab",
  "bamboo_stairs",
  "bamboo_slab",
  "bamboo_fence",
  "bamboo_fence_gate",
  "bamboo_door",
  "bamboo_trapdoor",
  "bamboo_pressure_plate",
  "bamboo_button",
  "bamboo_sign",
  "bamboo_wall_sign",
  "bamboo_hanging_sign",
  "bamboo_wall_hanging_sign"
];

const RAW_STONE_BLOCKS = [
  "stone",
  "cobblestone",
  "granite",
  "diorite",
  "andesite",
  "deepslate",
  "cobbled_deepslate",
  "tuff",
  "calcite",
  "dripstone_block",
  "sandstone",
  "red_sandstone"
];

const STONE_BLOCKS = [
  "stone",
  "cobblestone",
  "mossy_cobblestone",
  "stone_bricks",
  "mossy_stone_bricks",
  "cracked_stone_bricks",
  "granite",
  "polished_granite",
  "diorite",
  "polished_diorite",
  "andesite",
  "polished_andesite",
  "deepslate",
  "cobbled_deepslate",
  "polished_deepslate",
  "deepslate_bricks",
  "cracked_deepslate_bricks",
  "deepslate_tiles",
  "cracked_deepslate_tiles",
  "tuff",
  "polished_tuff",
  "tuff_bricks",
  "calcite",
  "dripstone_block",
  "sandstone",
  "red_sandstone"
];

const TERRAIN_BLOCKS = [
  "dirt",
  "grass_block",
  "coarse_dirt",
  "rooted_dirt",
  "mud",
  "packed_mud",
  "sand",
  "red_sand",
  "gravel",
  "clay"
];

const GROUND_COVER_BLOCKS = [
  "pink_petals",
  "leaf_litter",
  "moss_carpet",
  "short_grass",
  "fern",
  "dead_bush"
];

const COMMON_MISC_BLOCKS = [
  "moss_block",
  "snow_block",
  "snow",
  "ice",
  "packed_ice",
  "blue_ice",
  "glass",
  "bricks",
  "mud_bricks",
  "glass_pane",
  "cobweb"
];

const PROTECTED_BLOCKS = new Set([
  "chest",
  "trapped_chest",
  "ender_chest",
  "barrel",
  "furnace",
  "blast_furnace",
  "smoker",
  "crafting_table",
  "hopper",
  "dispenser",
  "dropper",
  "spawner",
  "beacon",
  "brewing_stand",
  "enchanting_table",
  "anvil",
  "chipped_anvil",
  "damaged_anvil",
  "bell",
  "lectern",
  "jukebox",
  "note_block",
  "command_block",
  "chain_command_block",
  "repeating_command_block",
  "structure_block",
  "jigsaw",
  "respawn_anchor",
  "end_portal_frame",
  "campfire",
  "soul_campfire",
  "composter"
]);

const MARKER_ITEM_NAMES = new Set([
  "dirt",
  "coarse_dirt",
  "cobblestone",
  "mossy_cobblestone",
  "stone",
  "andesite",
  "granite",
  "diorite",
  "oak_planks",
  "spruce_planks",
  "birch_planks",
  "jungle_planks",
  "acacia_planks",
  "dark_oak_planks",
  "mangrove_planks",
  "cherry_planks",
  "pale_oak_planks",
  "bamboo_planks"
]);

const AIR_BLOCKS = new Set(["air", "cave_air", "void_air"]);
const DEFAULT_MAX_ACTIONS = 6;
const MAX_USER_COMMAND_ACTIONS = 64;
const DEFAULT_SEARCH_DISTANCE = 6;
const DEFAULT_MARKER_TRAVEL_DISTANCE = 24;
const DEFAULT_MIN_RESOURCE_COUNT = 8;
const DEFAULT_MIN_MARKER_STACK = 4;

function addRegistryBlock(catalog, availableNames, name, category, options = {}) {
  if (!availableNames.has(name)) return;
  catalog.set(name, {
    name,
    category,
    structural: Boolean(options.structural),
    placeable: Boolean(options.placeable)
  });
}

function buildCommonBlockCatalog(blocksByName = {}) {
  const availableNames = new Set(Object.keys(blocksByName || {}));
  const catalog = new Map();

  for (const wood of WOOD_TYPES) {
    for (const suffix of WOOD_COMPONENT_SUFFIXES) {
      const name = wood + "_" + suffix;
      const raw = suffix === "log";
      addRegistryBlock(
        catalog,
        availableNames,
        name,
        raw ? "wood_raw" : "wood_component",
        {
          structural: !raw,
          placeable: suffix === "planks" || raw
        }
      );
    }

    addRegistryBlock(
      catalog,
      availableNames,
      "stripped_" + wood + "_log",
      "wood_raw",
      { placeable: true }
    );
    addRegistryBlock(
      catalog,
      availableNames,
      "stripped_" + wood + "_wood",
      "wood_component",
      { structural: true, placeable: true }
    );
  }

  for (const name of BAMBOO_BLOCKS) {
    const raw = name === "bamboo";
    addRegistryBlock(
      catalog,
      availableNames,
      name,
      raw ? "wood_raw" : "wood_component",
      {
        structural: !raw,
        placeable:
          name === "bamboo_block" ||
          name === "stripped_bamboo_block" ||
          name === "bamboo_planks" ||
          name === "bamboo_mosaic"
      }
    );
  }

  for (const name of RAW_STONE_BLOCKS) {
    addRegistryBlock(catalog, availableNames, name, "stone_raw", { placeable: true });
  }
  for (const name of STONE_BLOCKS) {
    if (RAW_STONE_BLOCKS.includes(name)) continue;
    addRegistryBlock(
      catalog,
      availableNames,
      name,
      "stone_component",
      { structural: true, placeable: true }
    );
  }

  for (const name of TERRAIN_BLOCKS) {
    addRegistryBlock(catalog, availableNames, name, "terrain", { placeable: true });
  }

  for (const name of GROUND_COVER_BLOCKS) {
    addRegistryBlock(catalog, availableNames, name, "ground_cover");
  }

  for (const name of COMMON_MISC_BLOCKS) {
    addRegistryBlock(
      catalog,
      availableNames,
      name,
      "common_misc",
      { placeable: name !== "cobweb" && name !== "glass_pane" }
    );
  }

  return catalog;
}

function inventoryItems(bot) {
  if (!bot || !bot.inventory || typeof bot.inventory.items !== "function") {
    return [];
  }
  const items = bot.inventory.items();
  return Array.isArray(items) ? items : [];
}

function countItems(items, predicate) {
  return items.reduce((total, item) => {
    if (!item || !predicate(item.name, item)) return total;
    return total + Math.max(0, Number(item.count) || 0);
  }, 0);
}

function isWoodStockItem(name) {
  return (
    /^(stripped_)?(oak|spruce|birch|jungle|acacia|dark_oak|mangrove|cherry|pale_oak)_(log|wood|planks)$/.test(name) ||
    name === "bamboo" ||
    name === "bamboo_block" ||
    name === "stripped_bamboo_block" ||
    name === "bamboo_planks"
  );
}

function isStoneStockItem(name) {
  return RAW_STONE_BLOCKS.includes(name);
}

function isTerrainStockItem(name) {
  return TERRAIN_BLOCKS.includes(name);
}

function blockDistance(a, b) {
  if (!a || !b) return Infinity;
  const dx = Number(a.x) - Number(b.x);
  const dy = Number(a.y) - Number(b.y);
  const dz = Number(a.z) - Number(b.z);
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

function isPlayerSupportBlock(bot, block) {
  if (!bot || !bot.entity || !bot.entity.position || !block || !block.position) {
    return false;
  }

  const position = bot.entity.position;
  const supportY = Math.floor(Number(position.y)) - 1;

  return (
    Math.floor(Number(block.position.x)) === Math.floor(Number(position.x)) &&
    Math.floor(Number(block.position.z)) === Math.floor(Number(position.z)) &&
    Math.floor(Number(block.position.y)) === supportY
  );
}



function inventoryTotalsByName(bot) {
  const totals = {};
  for (const item of inventoryItems(bot)) {
    if (!item || typeof item.name !== "string") continue;
    totals[item.name] = (totals[item.name] || 0) + Math.max(0, Number(item.count) || 0);
  }
  return totals;
}

function inventoryDelta(before, after) {
  const changes = {};
  for (const [name, count] of Object.entries(after)) {
    const difference = Number(count) - (Number(before[name]) || 0);
    if (difference > 0) changes[name] = difference;
  }
  return changes;
}

function waitForPathfinderGoal(bot, goal, timeoutMs) {
  if (
    !bot ||
    typeof bot.on !== "function" ||
    typeof bot.removeListener !== "function" ||
    !bot.pathfinder ||
    typeof bot.pathfinder.setGoal !== "function"
  ) {
    return Promise.reject(new Error("pickup_navigation_unavailable"));
  }

  let cancelWait = () => {};
  const promise = new Promise((resolve, reject) => {
    let settled = false;
    let timeoutId = null;
    const finish = (error = null) => {
      if (settled) return;
      settled = true;
      if (timeoutId) clearTimeout(timeoutId);
      bot.removeListener("goal_reached", onGoalReached);
      bot.removeListener("path_update", onPathUpdate);
      bot.removeListener("goal_updated", onGoalUpdated);
      bot.removeListener("path_stop", onPathStop);
      if (error) reject(error);
      else resolve();
    };
    cancelWait = () => {
      const error = new Error("pickup_cancelled");
      error.code = "PICKUP_CANCELLED";
      finish(error);
    };

    const onGoalReached = reachedGoal => {
      // In mineflayer-pathfinder 2.4.5 this event is emitted before the
      // internal goal is cleared. Use its goal argument as the identity.
      if (reachedGoal === goal || (
        reachedGoal == null &&
        bot.pathfinder.goal === goal
      )) {
        finish();
      }
    };
    const onPathUpdate = result => {
      if (!result || typeof result.status !== "string") return;
      if (result.status === "noPath") {
        const error = new Error("No path to the item drop.");
        error.code = "NO_PATH";
        finish(error);
      } else if (result.status === "timeout") {
        const error = new Error("Pathfinder timed out while locating the item drop.");
        error.code = "PATH_TIMEOUT";
        finish(error);
      }
      // "partial" is an in-progress search on 2.4.5; do not mistake it for
      // arrival. Continue waiting for a final result or goal_reached.
    };
    const onGoalUpdated = updatedGoal => {
      if (updatedGoal !== goal) {
        const error = new Error("Pickup navigation was replaced by another goal.");
        error.code = "GOAL_REPLACED";
        finish(error);
      }
    };
    const onPathStop = () => {
      const error = new Error("Pickup pathfinding stopped before reaching the item.");
      error.code = "PATH_STOPPED";
      finish(error);
    };

    bot.on("goal_reached", onGoalReached);
    bot.on("path_update", onPathUpdate);
    bot.on("goal_updated", onGoalUpdated);
    bot.on("path_stop", onPathStop);
    timeoutId = setTimeout(() => {
      const error = new Error("Timed out while navigating to the item drop.");
      error.code = "PATH_TIMEOUT";
      finish(error);
    }, timeoutMs);

    try {
      bot.pathfinder.setGoal(goal);
      // Handle an already-satisfied goal for pathfinder implementations that
      // do not emit goal_reached until a subsequent physics tick.
      const position = bot.entity && bot.entity.position;
      const floored = position && typeof position.floored === "function"
        ? position.floored()
        : position;
      if (typeof goal.isEnd === "function" && floored && goal.isEnd(floored)) {
        finish();
      }
    } catch (error) {
      finish(error);
    }
  });
  promise.cancel = () => cancelWait();
  return promise;
}

async function collectNearestItemDrop(bot, origin, recordEvent = () => {}, options = {}) {
  const emitEvent = (eventType, details) => {
    try {
      recordEvent(eventType, details);
    } catch (error) {
      // Telemetry is best-effort; it must never bypass pickup cleanup.
      console.error("[MINEBRAIN] Item-pickup telemetry failed:", error && error.message
        ? error.message
        : String(error));
    }
  };
  const GoalNear = pathfinderGoals && pathfinderGoals.GoalNear;
  const movementAuthority = options.movementAuthority;
  const prepareMovement = typeof options.prepareMovement === "function"
    ? options.prepareMovement
    : bot && bot.pathfinder &&
      typeof bot.pathfinder.prepareMovementForPickup === "function"
      ? bot.pathfinder.prepareMovementForPickup
      : null;
  if (
    !bot ||
    !bot.entity ||
    !bot.entities ||
    !bot.pathfinder ||
    typeof bot.pathfinder.setGoal !== "function" ||
    typeof GoalNear !== "function"
  ) {
    return { attempted: false, success: false, reason: "pickup_navigation_unavailable" };
  }
  if (!prepareMovement) {
    emitEvent("item_pickup_rejected", { reason: "pickup_movement_profile_unavailable" });
    return { attempted: false, success: false, reason: "pickup_movement_profile_unavailable" };
  }
  if (
    !movementAuthority ||
    typeof movementAuthority.acquire !== "function" ||
    typeof movementAuthority.release !== "function" ||
    typeof movementAuthority.snapshot !== "function"
  ) {
    emitEvent("item_pickup_rejected", { reason: "movement_authority_unavailable" });
    return { attempted: false, success: false, reason: "movement_authority_unavailable" };
  }
  const activeController = movementAuthority.snapshot();
  if (bot.pathfinder.goal || activeController) {
    emitEvent("item_pickup_rejected", {
      reason: "movement_controller_busy",
      active_controller: activeController
    });
    return { attempted: false, success: false, reason: "movement_controller_busy" };
  }

  const initialWaitMs = Number.isFinite(Number(options.initialWaitMs))
    ? Math.max(0, Math.min(2000, Number(options.initialWaitMs)))
    : 250;
  if (initialWaitMs > 0) {
    await new Promise(resolve => setTimeout(resolve, initialWaitMs));
  }
  const shouldCancel = () => {
    if (typeof options.shouldCancel !== "function") return false;
    try {
      return options.shouldCancel() === true;
    } catch {
      return true;
    }
  };
  if (shouldCancel()) {
    emitEvent("item_pickup_cancelled", { reason: "pickup_cancelled_before_navigation" });
    return { attempted: false, success: false, reason: "pickup_cancelled" };
  }
  // Another navigation task can start while the bounded initial wait yields.
  // Recheck immediately before scanning/acquiring so pickup never replaces it.
  const activeControllerAfterWait = movementAuthority.snapshot();
  if (bot.pathfinder.goal || activeControllerAfterWait) {
    emitEvent("item_pickup_rejected", {
      reason: "movement_controller_busy",
      active_controller: activeControllerAfterWait
    });
    return { attempted: false, success: false, reason: "movement_controller_busy" };
  }

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(2, Math.min(20, Number(options.maxDistance)))
    : 8;
  const drops = Object.values(bot.entities)
    .filter(entity => {
      if (!entity || !entity.position) return false;
      return String(entity.name || "").toLowerCase() === "item" ||
        String(entity.objectType || "").toLowerCase() === "item";
    })
    .map(entity => ({
      entity,
      distance: origin && typeof entity.position.distanceTo === "function"
        ? entity.position.distanceTo(origin)
        : entity.position.distanceTo(bot.entity.position)
    }))
    .filter(entry => Number.isFinite(entry.distance) && entry.distance <= maxDistance)
    .sort((a, b) => a.distance - b.distance);

  if (drops.length === 0) {
    return { attempted: false, success: false, reason: "no_nearby_item_drop" };
  }

  const target = drops[0].entity;
  const movementLease = movementAuthority.acquire("pathfinder", {
    reason: options.movementReason || "item_drop_pickup",
    target_entity_id: target.id
  });
  if (!movementLease) {
    const result = {
      attempted: false,
      success: false,
      reason: "movement_control_not_granted",
      entity_id: target.id
    };
    emitEvent("item_pickup_rejected", result);
    return result;
  }
  const before = inventoryTotalsByName(bot);
  let collectionEventSeen = false;
  const onCollect = (collector, collected) => {
    if (
      collector &&
      bot.entity &&
      collector.id === bot.entity.id &&
      collected &&
      collected.id === target.id
    ) {
      collectionEventSeen = true;
    }
  };

  if (typeof bot.on === "function") bot.on("playerCollect", onCollect);
  emitEvent("item_pickup_started", {
    entity_id: target.id,
    distance: Number(drops[0].distance.toFixed(2)),
    target: {
      x: Number(target.position.x),
      y: Number(target.position.y),
      z: Number(target.position.z)
    }
  });

  let cancellationTimer = null;
  let cancellationPromise = null;
  let navigationPromise = null;
  let pickupGoal = null;
  const clearPickupGoalIfOwned = () => {
    const activeLease = movementAuthority.snapshot();
    const stillOwnsLease = Boolean(activeLease && activeLease.token === movementLease.token);
    const stillOwnsGoal = Boolean(pickupGoal && bot.pathfinder && bot.pathfinder.goal === pickupGoal);
    if (!stillOwnsLease || !stillOwnsGoal) {
      if (pickupGoal && bot.pathfinder && bot.pathfinder.goal) {
        try {
          emitEvent("item_pickup_goal_preserved", {
            entity_id: target.id,
            reason: "pickup_no_longer_owns_navigation",
            lease_still_owned: stillOwnsLease,
            goal_still_owned: stillOwnsGoal
          });
        } catch {
          // A telemetry failure must not interrupt navigation cleanup.
        }
      }
      return false;
    }
    try {
      bot.pathfinder.setGoal(null);
      return true;
    } catch (error) {
      try {
        emitEvent("item_pickup_cleanup_failed", {
          entity_id: target.id,
          message: error && error.message ? error.message : String(error)
        });
      } catch {
        // A telemetry failure must not interrupt lease release.
      }
      return false;
    }
  };
  try {
    if (prepareMovement() !== true) {
      throw new Error("The conservative pickup movement profile could not be applied.");
    }
    pickupGoal = new GoalNear(
      Number(target.position.x),
      Number(target.position.y),
      Number(target.position.z),
      1
    );

    const timeoutMs = Math.max(4500, Math.min(10000, Math.round(maxDistance * 500)));
    navigationPromise = waitForPathfinderGoal(bot, pickupGoal, timeoutMs);
    const navigationPromises = [navigationPromise];
    if (typeof options.shouldCancel === "function") {
      cancellationPromise = new Promise((_, reject) => {
        const pollMs = Number.isFinite(Number(options.cancellationPollMs))
          ? Math.max(10, Math.min(1000, Number(options.cancellationPollMs)))
          : 100;
        cancellationTimer = setInterval(() => {
          if (shouldCancel()) reject(new Error("pickup_cancelled"));
        }, pollMs);
      });
      navigationPromises.push(cancellationPromise);
    }
    await Promise.race(navigationPromises);

    if (shouldCancel()) throw new Error("pickup_cancelled");
    const settlePromise = typeof bot.waitForTicks === "function"
      ? bot.waitForTicks(10)
      : new Promise(resolve => setTimeout(resolve, 500));
    // Keep pause/death/shutdown cancellation active during the post-navigation
    // pickup verification window, not only while pathfinding is in progress.
    await (cancellationPromise
      ? Promise.race([settlePromise, cancellationPromise])
      : settlePromise);
    if (shouldCancel()) throw new Error("pickup_cancelled");

    const after = inventoryTotalsByName(bot);
    const delta = inventoryDelta(before, after);
    const entityGone = !bot.entities[target.id];
    const verified = collectionEventSeen || (entityGone && Object.keys(delta).length > 0);
    const result = {
      attempted: true,
      success: verified,
      reason: verified ? "pickup_verified" : "pickup_not_verified",
      entity_id: target.id,
      inventory_delta: delta
    };
    emitEvent(verified ? "item_pickup_verified" : "item_pickup_unverified", result);
    return result;
  } catch (error) {
    if (error && error.message === "pickup_cancelled") {
      const result = {
        attempted: true,
        success: false,
        reason: "pickup_cancelled",
        entity_id: target.id
      };
      emitEvent("item_pickup_cancelled", result);
      return result;
    }

    const result = {
      attempted: true,
      success: false,
      reason: "pickup_navigation_failed",
      entity_id: target.id,
      message: error && error.message ? error.message : String(error)
    };
    emitEvent("item_pickup_failed", result);
    return result;
  } finally {
    if (navigationPromise && typeof navigationPromise.cancel === "function") {
      navigationPromise.cancel();
    }
    if (cancellationTimer) clearInterval(cancellationTimer);
    if (typeof bot.removeListener === "function") {
      bot.removeListener("playerCollect", onCollect);
    }
    try {
      clearPickupGoalIfOwned();
    } finally {
      movementAuthority.release(movementLease, "item_drop_pickup_finished");
    }
  }
}

function findCompatibleTool(bot, block) {
  const requiredTools = block && block.harvestTools
    ? Object.keys(block.harvestTools).filter(key => block.harvestTools[key])
    : [];

  if (requiredTools.length === 0) return { required: false, item: null };

  const held = bot && bot.heldItem;
  if (held && requiredTools.includes(String(held.type))) {
    return { required: true, item: held };
  }

  const candidate = inventoryItems(bot)
    .filter(item => item && requiredTools.includes(String(item.type)))
    .sort((a, b) => {
      const score = item => {
        const name = String(item.name || "");
        if (name.includes("netherite")) return 5;
        if (name.includes("diamond")) return 4;
        if (name.includes("iron")) return 3;
        if (name.includes("stone")) return 2;
        if (name.includes("wooden")) return 1;
        return 0;
      };
      return score(b) - score(a);
    })[0];

  return { required: true, item: candidate || null };
}

function isProtectedUtilityName(name) {
  const value = String(name || "").toLowerCase();
  return PROTECTED_BLOCKS.has(value) || value.endsWith("_shulker_box") || value.endsWith("_bed");
}

function isSafeCommonBlock(bot, block, catalog, options = {}) {
  if (!bot || !block || !block.position || !catalog || !catalog.has(block.name)) {
    return false;
  }
  if (isProtectedUtilityName(block.name) || block.diggable === false) return false;

  const definition = catalog.get(block.name);
  if (
    definition &&
    definition.structural &&
    options.allowStructureComponents !== true
  ) {
    return false;
  }

  if (isPlayerSupportBlock(bot, block)) return false;
  if (
    options.ignoreReachability !== true &&
    typeof bot.canDigBlock === "function" &&
    !bot.canDigBlock(block)
  ) return false;
  if (
    options.ignoreVisibility !== true &&
    typeof bot.canSeeBlock === "function" &&
    !bot.canSeeBlock(block)
  ) return false;

  const tool = findCompatibleTool(bot, block);
  if (tool.required && !tool.item) return false;

  return true;
}

function findNearbyBlocks(bot, catalog, categories, options = {}) {
  if (
    !bot ||
    !bot.entity ||
    !bot.entity.position ||
    typeof bot.findBlocks !== "function" ||
    typeof bot.blockAt !== "function"
  ) {
    return [];
  }

  const maxAllowedDistance = options.allowLongRange === true ? 64 : 12;
  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(1, Math.min(maxAllowedDistance, Number(options.maxDistance)))
    : DEFAULT_SEARCH_DISTANCE;
  const categorySet = new Set(Array.isArray(categories) ? categories : [categories]);

  const positions = bot.findBlocks({
    matching: block => {
      if (!block || !catalog.has(block.name)) return false;
      const definition = catalog.get(block.name);
      return categorySet.has(definition.category);
    },
    maxDistance,
    count: Math.max(1, Math.min(128, Number(options.count) || 64))
  });

  if (!Array.isArray(positions)) return [];

  const protectedPositions = bot.findBlocks({
    matching: block => Boolean(block && isProtectedUtilityName(block.name)),
    maxDistance: Math.min(options.allowLongRange === true ? 64 : 16, maxDistance + 3),
    count: 64
  });
  const protectedBlocks = Array.isArray(protectedPositions)
    ? protectedPositions
    : [];

  return positions
    .map(position => bot.blockAt(position))
    .filter(block => isSafeCommonBlock(bot, block, catalog, options))
    .filter(block => !protectedBlocks.some(position =>
      blockDistance(position, block.position) <= 2.5
    ))
    .sort((a, b) =>
      blockDistance(a.position, bot.entity.position) -
      blockDistance(b.position, bot.entity.position)
    );
}

function chooseAutonomousBreakTarget(bot, catalog, options = {}) {
  const items = inventoryItems(bot);
  const minimum = Number.isFinite(Number(options.minimumResourceCount))
    ? Math.max(1, Number(options.minimumResourceCount))
    : DEFAULT_MIN_RESOURCE_COUNT;
  const searchDistance = options.searchDistance || DEFAULT_SEARCH_DISTANCE;

  const woodCount = countItems(items, name => isWoodStockItem(name));
  if (woodCount < minimum) {
    const wood = findNearbyBlocks(bot, catalog, ["wood_raw"], {
      maxDistance: searchDistance
    })[0];
    if (wood) {
      return {
        action: "break",
        intent: "gather_wood",
        reason: "wood_inventory_below_target",
        resource_count: woodCount,
        target: wood,
        tool: findCompatibleTool(bot, wood).item
      };
    }
  }

  const stoneCount = countItems(items, name => isStoneStockItem(name));
  const hasPickaxe = items.some(item => /_pickaxe$/.test(String(item.name || ""))) ||
    Boolean(bot && bot.heldItem && /_pickaxe$/.test(String(bot.heldItem.name || "")));
  if (stoneCount < minimum && hasPickaxe) {
    const stone = findNearbyBlocks(bot, catalog, ["stone_raw"], {
      maxDistance: searchDistance
    })[0];
    if (stone) {
      return {
        action: "break",
        intent: "gather_stone",
        reason: "stone_inventory_below_target",
        resource_count: stoneCount,
        target: stone,
        tool: findCompatibleTool(bot, stone).item
      };
    }
  }

  const terrainCount = countItems(items, name => isTerrainStockItem(name));
  if (terrainCount < minimum) {
    const terrain = findNearbyBlocks(bot, catalog, ["terrain"], {
      maxDistance: searchDistance
    })[0];
    if (terrain) {
      return {
        action: "break",
        intent: "gather_terrain",
        reason: "terrain_inventory_below_target",
        resource_count: terrainCount,
        target: terrain,
        tool: findCompatibleTool(bot, terrain).item
      };
    }
  }

  return null;
}

function isMarkerItem(item) {
  if (!item || typeof item.name !== "string") return false;
  return MARKER_ITEM_NAMES.has(item.name) || (
    /^(oak|spruce|birch|jungle|acacia|dark_oak|mangrove|cherry|pale_oak)_planks$/.test(item.name)
  );
}

function findMarkerItem(bot, minimumStack = DEFAULT_MIN_MARKER_STACK) {
  return inventoryItems(bot)
    .filter(item => isMarkerItem(item) && Number(item.count) >= minimumStack)
    .sort((a, b) => {
      const priority = name => {
        if (name === "dirt") return 0;
        if (name === "cobblestone") return 1;
        if (name.endsWith("_planks")) return 2;
        return 3;
      };
      return priority(a.name) - priority(b.name);
    })[0] || null;
}

function isTargetOccupiedByEntity(bot, targetPosition) {
  const center = targetPosition.offset(0.5, 0.5, 0.5);
  return Object.values(bot.entities || {}).some(entity => {
    if (!entity || entity === bot.entity || !entity.position) return false;
    return blockDistance(entity.position, center) < 1.0;
  });
}

function findSafeMarkerPlacement(bot, options = {}) {
  if (!bot || !bot.entity || !bot.entity.position || typeof bot.blockAt !== "function") {
    return null;
  }

  const position = bot.entity.position;
  const baseX = Math.floor(position.x);
  const baseY = Math.floor(position.y) - 1;
  const baseZ = Math.floor(position.z);
  const offsets = [
    [1, 0], [-1, 0], [0, 1], [0, -1],
    [2, 0], [-2, 0], [0, 2], [0, -2],
    [1, 1], [1, -1], [-1, 1], [-1, -1]
  ];
  const candidates = [];

  for (const [dx, dz] of offsets) {
    const support = bot.blockAt(new Vec3(baseX + dx, baseY, baseZ + dz));
    if (!support || support.boundingBox !== "block") continue;
    if (isProtectedUtilityName(support.name)) continue;
    if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(support)) continue;

    const faceVector = new Vec3(0, 1, 0);
    const targetPosition = support.position.offset(0, 1, 0);
    const targetBlock = bot.blockAt(targetPosition);
    if (!targetBlock || !AIR_BLOCKS.has(targetBlock.name)) continue;

    // Never place into the player's own feet/head column.
    if (
      Math.floor(targetPosition.x) === baseX &&
      Math.floor(targetPosition.z) === baseZ
    ) {
      continue;
    }

    if (blockDistance(position, targetPosition) > 4.5) continue;
    if (isTargetOccupiedByEntity(bot, targetPosition)) continue;

    candidates.push({
      support,
      targetPosition,
      faceVector,
      distance: blockDistance(position, targetPosition)
    });
  }

  candidates.sort((a, b) => a.distance - b.distance);
  return candidates[0] || null;
}

function distanceFromMarker(bot, markerPosition) {
  if (!bot || !bot.entity || !bot.entity.position || !markerPosition) return Infinity;
  const dx = bot.entity.position.x - markerPosition.x;
  const dz = bot.entity.position.z - markerPosition.z;
  return Math.hypot(dx, dz);
}

function createBlockAutonomy(bot, options = {}) {
  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const catalog = buildCommonBlockCatalog(
    bot && bot.registry ? bot.registry.blocksByName : {}
  );
  const maxActions = Number.isFinite(Number(options.maxActions))
    ? Math.max(1, Math.min(24, Math.floor(options.maxActions)))
    : DEFAULT_MAX_ACTIONS;
  const markerTravelDistance = Number.isFinite(Number(options.markerTravelDistance))
    ? Math.max(8, Math.min(128, Number(options.markerTravelDistance)))
    : DEFAULT_MARKER_TRAVEL_DISTANCE;

  let busy = false;
  let digging = false;
  let currentDigReason = null;
  let actionsCompleted = 0;
  let manualActionsCompleted = 0;
  let availabilityCachedAt = 0;
  let availabilityCache = { available: false, action: "idle", intent: null, reason: "not_checked" };
  let lastMarkerPosition = bot && bot.entity && bot.entity.position
    ? bot.entity.position.clone()
    : null;

  async function restoreHeldItem(previousItem) {
    try {
      if (previousItem) {
        const stillAvailable = inventoryItems(bot).some(item =>
          item.slot === previousItem.slot &&
          item.type === previousItem.type
        );
        if (stillAvailable) await bot.equip(previousItem, "hand");
      } else if (bot && typeof bot.unequip === "function" && bot.heldItem) {
        await bot.unequip("hand");
      }
    } catch (error) {
      recordEvent("block_tool_restore_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
  }

  async function executeBreak(decision) {
    const target = decision.target;
    const position = {
      x: Number(target.position.x),
      y: Number(target.position.y),
      z: Number(target.position.z)
    };
    const latest = bot.blockAt(target.position);

    if (
      !latest ||
      latest.name !== target.name ||
      !isSafeCommonBlock(bot, latest, catalog)
    ) {
      return {
        success: false,
        action: "break",
        reason: "target_changed_or_unsafe",
        target: position,
        block_name: target.name
      };
    }

    recordEvent("block_break_started", {
      intent: decision.intent,
      reason: decision.reason,
      target: position,
      block_name: latest.name,
      tool_name: bot.heldItem && bot.heldItem.name ? bot.heldItem.name : null
    });

    try {
      digging = true;
      currentDigReason = null;
      await bot.dig(latest, true);

      const resultingBlock = bot.blockAt(target.position);
      const verified = Boolean(
        resultingBlock && AIR_BLOCKS.has(resultingBlock.name)
      );
      const result = {
        success: verified,
        action: "break",
        reason: verified
          ? "block_removed"
          : currentDigReason || "block_removal_not_verified",
        intent: decision.intent,
        target: position,
        block_name: latest.name,
        resulting_block: resultingBlock ? resultingBlock.name : null
      };

      recordEvent(
        verified ? "block_break_verified" :
          currentDigReason ? "block_break_interrupted" : "block_break_unverified",
        result
      );

      // Item drops remain part of the world observation. The neural policy
      // decides whether to approach them; the block adapter does not pathfind
      // to a selected drop on its own.
      return result;
    } catch (error) {
      const result = {
        success: false,
        action: "break",
        reason: currentDigReason || "dig_failed",
        target: position,
        block_name: latest.name,
        message: error && error.message ? error.message : String(error)
      };
      recordEvent(
        currentDigReason ? "block_break_interrupted" : "block_break_failed",
        result
      );
      return result;
    } finally {
      digging = false;
      currentDigReason = null;
      // The policy owns equipment selection; the adapter does not swap tools.
    }
  }

  async function executePlace(decision) {
    const item = decision.item;
    const placement = decision.placement;
    const expectedName = item.name;
    const previousHeldItem = bot.heldItem || null;
    const target = {
      x: Number(placement.targetPosition.x),
      y: Number(placement.targetPosition.y),
      z: Number(placement.targetPosition.z)
    };

    recordEvent("block_place_started", {
      intent: "mark_exploration_route",
      reason: decision.reason,
      item_name: item.name,
      target
    });

    try {
      await bot.equip(item, "hand");
      await bot.placeBlock(placement.support, placement.faceVector);

      const resultingBlock = bot.blockAt(placement.targetPosition);
      const verified = Boolean(resultingBlock && resultingBlock.name === expectedName);
      const result = {
        success: verified,
        action: "place",
        reason: verified ? "block_placed" : "placement_not_verified",
        item_name: expectedName,
        target,
        resulting_block: resultingBlock ? resultingBlock.name : null
      };

      recordEvent(
        verified ? "block_place_verified" : "block_place_unverified",
        result
      );
      if (verified) lastMarkerPosition = bot.entity.position.clone();
      return result;
    } catch (error) {
      const result = {
        success: false,
        action: "place",
        reason: "placement_failed",
        item_name: expectedName,
        target,
        message: error && error.message ? error.message : String(error)
      };
      recordEvent("block_place_failed", result);
      return result;
    } finally {
      await restoreHeldItem(previousHeldItem);
    }
  }

  function candidates() {
    const categories = ["wood_raw", "stone_raw", "terrain"].filter(category =>
      [...catalog.values()].some(definition => definition && definition.category === category)
    );
    return findNearbyBlocks(bot, catalog, categories, {
      maxDistance: options.searchDistance || DEFAULT_SEARCH_DISTANCE,
      count: 64
    }).slice(0, 8).map(block => {
      const definition = catalog.get(block.name);
      const tool = findCompatibleTool(bot, block);
      return {
        block_name: block.name,
        block_type: Number(block.type) || 0,
        category: definition ? definition.category : "unknown",
        position: {
          x: Number(block.position.x),
          y: Number(block.position.y),
          z: Number(block.position.z)
        },
        distance: Number(blockDistance(block.position, bot.entity.position).toFixed(2)),
        has_compatible_tool: Boolean(tool.item)
      };
    });
  }

  function decisionForCandidate(candidate) {
    if (!candidate || !candidate.position || typeof candidate.block_name !== "string") {
      return { action: "idle", reason: "invalid_policy_resource_target" };
    }
    const position = new Vec3(
      Number(candidate.position.x),
      Number(candidate.position.y),
      Number(candidate.position.z)
    );
    const block = bot && typeof bot.blockAt === "function" ? bot.blockAt(position) : null;
    if (!block || block.name !== candidate.block_name) {
      return { action: "idle", reason: "policy_resource_target_changed" };
    }
    const definition = catalog.get(block.name);
    if (!definition || !isSafeCommonBlock(bot, block, catalog)) {
      return { action: "idle", reason: "policy_resource_target_not_safe_or_supported" };
    }
    const validated = findNearbyBlocks(bot, catalog, [definition.category], {
      maxDistance: options.searchDistance || DEFAULT_SEARCH_DISTANCE,
      count: 64
    }).find(entry =>
      entry && entry.name === block.name &&
      entry.position.x === block.position.x &&
      entry.position.y === block.position.y &&
      entry.position.z === block.position.z
    );
    if (!validated) return { action: "idle", reason: "policy_resource_target_not_available" };
    return {
      action: "break",
      intent: "neural_policy_selected_resource",
      reason: "policy_selected_candidate",
      target: validated,
      tool: null
    };
  }

  function chooseDecisionForBlockName(blockName, targetOptions = {}) {
    const definition = catalog.get(String(blockName || ""));
    if (!definition) return { action: "idle", reason: "block_not_in_safe_resource_catalog" };
    const requestedDistance = Number(targetOptions.maxDistance);
    const targetSearchOptions = {
      maxDistance: Number.isFinite(requestedDistance)
        ? requestedDistance
        : (options.searchDistance || DEFAULT_SEARCH_DISTANCE),
      allowLongRange: targetOptions.allowLongRange === true,
      ignoreReachability: targetOptions.ignoreReachability === true,
      ignoreVisibility: targetOptions.ignoreVisibility === true,
      count: Number.isFinite(Number(targetOptions.count))
        ? Number(targetOptions.count)
        : undefined
    };
    const requestedPosition = targetOptions.position;
    const target = findNearbyBlocks(bot, catalog, [definition.category], targetSearchOptions)
      .find(block =>
        block &&
        block.name === blockName &&
        (
          !requestedPosition ||
          (
            Number(block.position.x) === Number(requestedPosition.x) &&
            Number(block.position.y) === Number(requestedPosition.y) &&
            Number(block.position.z) === Number(requestedPosition.z)
          )
        )
      );
    if (!target) return { action: "idle", reason: "safe_block_not_visible_or_reachable" };
    return {
      action: "break",
      intent: "curiosity_investigate",
      reason: "curiosity_block_hypothesis",
      target,
      tool: findCompatibleTool(bot, target).item
    };
  }

  function chooseDecision() {
    const breakDecision = chooseAutonomousBreakTarget(bot, catalog, options);
    if (breakDecision) return breakDecision;

    const traveled = distanceFromMarker(bot, lastMarkerPosition);
    if (traveled < markerTravelDistance) {
      return {
        action: "idle",
        reason: "marker_distance_not_reached",
        distance_since_marker: Number(traveled.toFixed(2))
      };
    }

    const item = findMarkerItem(bot, options.minimumMarkerStack || DEFAULT_MIN_MARKER_STACK);
    if (!item) {
      return {
        action: "idle",
        reason: "no_surplus_marker_material",
        distance_since_marker: Number(traveled.toFixed(2))
      };
    }

    const placement = findSafeMarkerPlacement(bot);
    if (!placement) {
      return {
        action: "idle",
        reason: "no_safe_marker_location",
        distance_since_marker: Number(traveled.toFixed(2))
      };
    }

    return {
      action: "place",
      intent: "mark_exploration_route",
      reason: "traveled_far_with_surplus_material",
      item,
      placement,
      distance_since_marker: Number(traveled.toFixed(2))
    };
  }

  function availability() {
    if (Date.now() - availabilityCachedAt < 3000) return { ...availabilityCache };
    const visibleCandidates = candidates();
    availabilityCache = {
      available: visibleCandidates.length > 0,
      candidate_count: visibleCandidates.length,
      action: visibleCandidates.length > 0 ? "break" : "idle",
      intent: null,
      reason: visibleCandidates.length > 0 ? "safe_resource_candidates_visible" : "no_safe_resource_candidates"
    };
    availabilityCachedAt = Date.now();
    return { ...availabilityCache };
  }

  async function runCycle(trigger = "scheduled", plannedDecision = null) {
    if (busy) {
      return { success: false, action: "idle", reason: "interaction_busy" };
    }
    if (!bot || !bot.entity || !bot.entity.position) {
      return { success: false, action: "idle", reason: "bot_not_ready" };
    }
    const isUserCommand = trigger === "user_command";
    const actionLimit = isUserCommand ? MAX_USER_COMMAND_ACTIONS : maxActions;
    const completed = isUserCommand ? manualActionsCompleted : actionsCompleted;
    if (completed >= actionLimit) {
      recordEvent("block_autonomy_limit_reached", {
        trigger,
        max_actions: actionLimit,
        actions_completed: completed
      });
      return { success: false, action: "idle", reason: "action_limit_reached" };
    }

    const decision = plannedDecision || (trigger === "user_command" ? chooseDecision() : null);
    if (!decision) {
      return { success: false, action: "idle", reason: "neural_resource_target_required" };
    }
    recordEvent("block_autonomy_decision", {
      trigger,
      action: decision.action,
      intent: decision.intent || null,
      reason: decision.reason,
      target: decision.target
        ? {
            x: decision.target.position.x,
            y: decision.target.position.y,
            z: decision.target.position.z,
            block_name: decision.target.name
          }
        : null,
      resource_count: decision.resource_count ?? null,
      distance_since_marker: decision.distance_since_marker ?? null
    });

    if (decision.action === "idle") {
      recordEvent("block_autonomy_idle", {
        reason: decision.reason,
        distance_since_marker: decision.distance_since_marker ?? null
      });
      return { success: false, action: "idle", reason: decision.reason };
    }

    busy = true;
    try {
      const result = decision.action === "break"
        ? await executeBreak(decision)
        : await executePlace(decision);

      if (result.success) {
        if (isUserCommand) manualActionsCompleted += 1;
        else actionsCompleted += 1;
      }
      recordEvent("block_autonomy_action_finished", {
        ...result,
        actions_completed: isUserCommand ? manualActionsCompleted : actionsCompleted,
        max_actions: actionLimit,
        trigger,
        autonomous_actions_completed: actionsCompleted
      });
      return result;
    } finally {
      busy = false;
      availabilityCachedAt = 0;
    }
  }

  function resetManualCommandBudget() {
    manualActionsCompleted = 0;
  }

  function cancelCurrentDig(reason = "cancelled") {
    if (!digging || typeof bot.stopDigging !== "function") return false;
    currentDigReason = String(reason);
    try {
      bot.stopDigging();
      recordEvent("block_break_cancel_requested", { reason: currentDigReason });
      return true;
    } catch (error) {
      recordEvent("block_break_cancel_failed", {
        reason: currentDigReason,
        message: error && error.message ? error.message : String(error)
      });
      return false;
    }
  }

  return {
    runCycle,
    chooseDecision,
    candidates,
    decisionForCandidate,
    chooseDecisionForBlockName,
    availability,
    isBusy: () => busy,
    isDigging: () => digging,
    cancelCurrentDig,
    resetManualCommandBudget,
    get catalog() {
      return catalog;
    },
    get actionsCompleted() {
      return actionsCompleted;
    },
    get maxActions() {
      return maxActions;
    },
    get manualActionsCompleted() {
      return manualActionsCompleted;
    },
    get maxUserCommandActions() {
      return MAX_USER_COMMAND_ACTIONS;
    }
  };
}

module.exports = {
  WOOD_TYPES,
  WOOD_COMPONENT_SUFFIXES,
  BAMBOO_BLOCKS,
  RAW_STONE_BLOCKS,
  STONE_BLOCKS,
  TERRAIN_BLOCKS,
  GROUND_COVER_BLOCKS,
  COMMON_MISC_BLOCKS,
  PROTECTED_BLOCKS,
  DEFAULT_MAX_ACTIONS,
  DEFAULT_SEARCH_DISTANCE,
  DEFAULT_MARKER_TRAVEL_DISTANCE,
  buildCommonBlockCatalog,
  inventoryItems,
  countItems,
  isWoodStockItem,
  isStoneStockItem,
  isTerrainStockItem,
  isPlayerSupportBlock,
  isProtectedUtilityName,
  findCompatibleTool,
  inventoryTotalsByName,
  inventoryDelta,
  collectNearestItemDrop,
  isSafeCommonBlock,
  findNearbyBlocks,
  chooseAutonomousBreakTarget,
  findMarkerItem,
  findSafeMarkerPlacement,
  createBlockAutonomy
};
