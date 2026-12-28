"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { Vec3 } = require("vec3");

const MAX_CRAFT_ACTIONS = 12;
const MAX_RECIPE_TARGETS_TO_CHECK = 96;

const BASIC_PRIORITY = new Map([
  ["oak_planks", 10],
  ["spruce_planks", 11],
  ["birch_planks", 12],
  ["jungle_planks", 13],
  ["acacia_planks", 14],
  ["dark_oak_planks", 15],
  ["mangrove_planks", 16],
  ["cherry_planks", 17],
  ["pale_oak_planks", 18],
  ["bamboo_planks", 19],
  ["sticks", 30],
  ["crafting_table", 40],
  ["wooden_pickaxe", 50],
  ["stone_pickaxe", 51],
  ["wooden_shovel", 55],
  ["stone_shovel", 56],
  ["torch", 60],
  ["chest", 70],
  ["furnace", 80]
]);

const EXCLUDED_OUTPUT_PATTERN =
  /(^|_)(sword|bow|crossbow|trident|mace|arrow|tnt|firework|shield|helmet|chestplate|leggings|boots)(_|$)/;

function isSafeCraftOutput(name) {
  // Candidate discovery is registry-backed rather than a hand-maintained
  // positive whitelist. Keep exclusions for restricted combat/volatile item
  // families, then let the live recipe API determine everything else.
  return typeof name === "string" &&
    /^[a-z0-9_]{1,96}$/i.test(name) &&
    !EXCLUDED_OUTPUT_PATTERN.test(name.toLowerCase());
}

function itemCount(bot, name) {
  if (!bot || !bot.inventory || typeof bot.inventory.items !== "function") return 0;
  return bot.inventory.items()
    .filter(item => item && item.name === name)
    .reduce((total, item) => total + Math.max(0, Number(item.count) || 0), 0);
}

function itemStacks(bot) {
  if (!bot || !bot.inventory || typeof bot.inventory.items !== "function") return [];
  return bot.inventory.items();
}

function normalizeCraftingMemory(value) {
  return {
    version: 1,
    craftedOutputs: Array.isArray(value && value.craftedOutputs)
      ? value.craftedOutputs
      : [],
    actionsCompleted: Number.isFinite(Number(value && value.actionsCompleted))
      ? Number(value && value.actionsCompleted)
      : 0
  };
}

function isProtectedPlacementBlock(name) {
  const value = String(name || "");
  return value === "chest" ||
    value === "trapped_chest" ||
    value === "ender_chest" ||
    value === "barrel" ||
    value === "furnace" ||
    value === "crafting_table" ||
    value.endsWith("_shulker_box") ||
    value.endsWith("_bed");
}

function occupiedByEntity(bot, position) {
  const center = position.offset(0.5, 0.5, 0.5);
  return Object.values(bot.entities || {}).some(entity => {
    if (!entity || entity === bot.entity || !entity.position) return false;
    return entity.position.distanceTo(center) < 1;
  });
}

function findSafeTablePlacement(bot) {
  if (!bot || !bot.entity || !bot.entity.position || typeof bot.blockAt !== "function") {
    return null;
  }

  const pos = bot.entity.position;
  const x = Math.floor(pos.x);
  const y = Math.floor(pos.y) - 1;
  const z = Math.floor(pos.z);
  const offsets = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
  const candidates = [];

  for (const [dx, dz] of offsets) {
    const support = bot.blockAt(new Vec3(x + dx, y, z + dz));
    if (!support || support.boundingBox !== "block" || isProtectedPlacementBlock(support.name)) {
      continue;
    }
    if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(support)) continue;

    const target = support.position.offset(0, 1, 0);
    const targetBlock = bot.blockAt(target);
    if (!targetBlock || !["air", "cave_air", "void_air"].includes(targetBlock.name)) continue;
    if (Math.floor(target.x) === x && Math.floor(target.z) === z) continue;
    if (occupiedByEntity(bot, target)) continue;

    candidates.push({
      support,
      target,
      face: new Vec3(0, 1, 0),
      distance: target.distanceTo(pos)
    });
  }

  candidates.sort((a, b) => a.distance - b.distance);
  return candidates[0] || null;
}

function createCraftingAutonomy(bot, options = {}) {
  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const statePath = path.resolve(
    options.statePath || path.join(process.cwd(), "data", "minebrain_crafting.json")
  );
  const maxActions = Number.isFinite(Number(options.maxActions))
    ? Math.max(1, Math.min(32, Math.floor(options.maxActions)))
    : MAX_CRAFT_ACTIONS;

  let memory = normalizeCraftingMemory(null);
  let actionsThisRun = 0;
  let busy = false;
  let recipeScanOffset = 0;
  let policyCandidateOffset = 0;
  let availabilityCachedAt = 0;
  let availabilityCache = { available: false, action: "idle", output: null, reason: "not_checked" };

  function loadMemory() {
    try {
      if (fs.existsSync(statePath)) {
        memory = normalizeCraftingMemory(JSON.parse(fs.readFileSync(statePath, "utf8")));
      }
    } catch (error) {
      recordEvent("crafting_memory_load_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
  }

  function saveMemory() {
    try {
      fs.mkdirSync(path.dirname(statePath), { recursive: true });
      const temporaryPath = statePath + ".tmp";
      fs.writeFileSync(temporaryPath, JSON.stringify(memory, null, 2), "utf8");
      fs.renameSync(temporaryPath, statePath);
    } catch (error) {
      recordEvent("crafting_memory_save_failed", {
        message: error && error.message ? error.message : String(error)
      });
    }
  }

  function nearestCraftingTable() {
    const entry = bot && bot.registry && bot.registry.blocksByName
      ? bot.registry.blocksByName.crafting_table
      : null;
    if (!entry || !Number.isInteger(entry.id) || typeof bot.findBlock !== "function") {
      return null;
    }

    try {
      return bot.findBlock({
        matching: entry.id,
        maxDistance: 5
      });
    } catch {
      return null;
    }
  }

  function recipeCandidateForItem(item, table) {
    if (
      !bot ||
      !bot.registry ||
      !bot.registry.itemsByName ||
      !item ||
      !Number.isInteger(item.id) ||
      typeof item.name !== "string" ||
      !isSafeCraftOutput(item.name) ||
      typeof bot.recipesFor !== "function"
    ) return null;

    try {
      const recipes = bot.recipesFor(item.id, null, 1, table || null);
      if (!Array.isArray(recipes) || recipes.length === 0) return null;
      const recipe = recipes.find(candidate =>
        candidate && (!candidate.requiresTable || Boolean(table))
      );
      if (!recipe) return null;

      return {
        output: item.name,
        output_id: item.id,
        recipe,
        priority: BASIC_PRIORITY.has(item.name) ? BASIC_PRIORITY.get(item.name) : 100,
        already_known: memory.craftedOutputs.includes(item.name),
        current_count: itemCount(bot, item.name)
      };
    } catch {
      // Registry recipes differ by Minecraft version. A bad candidate must not
      // block discovery of other live recipes.
      return null;
    }
  }

  function recipeCandidates(table, { rotateRegistryWindow = false } = {}) {
    if (
      !bot ||
      !bot.registry ||
      !bot.registry.itemsByName ||
      typeof bot.recipesFor !== "function"
    ) return [];

    const entries = Object.values(bot.registry.itemsByName)
      .filter(item =>
        item && Number.isInteger(item.id) &&
        typeof item.name === "string" && isSafeCraftOutput(item.name)
      )
      .sort((a, b) => String(a.name).localeCompare(String(b.name)));

    let scannedEntries = entries.slice(0, MAX_RECIPE_TARGETS_TO_CHECK);
    if (rotateRegistryWindow && entries.length > MAX_RECIPE_TARGETS_TO_CHECK) {
      const start = recipeScanOffset % entries.length;
      scannedEntries = Array.from(
        { length: MAX_RECIPE_TARGETS_TO_CHECK },
        (_, index) => entries[(start + index) % entries.length]
      );
      recipeScanOffset = (start + MAX_RECIPE_TARGETS_TO_CHECK) % entries.length;
    }

    const candidates = [];
    for (const item of scannedEntries) {
      const candidate = recipeCandidateForItem(item, table);
      if (candidate) candidates.push(candidate);
    }
    return candidates;
  }

  function candidates() {
    const table = nearestCraftingTable();
    const available = recipeCandidates(table, { rotateRegistryWindow: true });
    if (available.length === 0) return [];

    // The policy parameter head has eight fixed indices. Rotate the visible
    // window through all currently discovered candidates so alphabetical order
    // cannot permanently hide later recipe families from the policy.
    const visibleCount = Math.min(8, available.length);
    const start = policyCandidateOffset % available.length;
    const visible = Array.from(
      { length: visibleCount },
      (_, index) => available[(start + index) % available.length]
    );
    policyCandidateOffset = (start + visibleCount) % available.length;

    return visible.map(candidate => ({
      output: candidate.output,
      output_id: candidate.output_id,
      current_count: candidate.current_count,
      already_known: candidate.already_known,
      requires_table: Boolean(candidate.recipe && candidate.recipe.requiresTable),
      ingredient_count: Array.isArray(candidate.recipe && candidate.recipe.ingredients)
        ? candidate.recipe.ingredients.length
        : 0,
      craftable: true
    }));
  }

  function decisionForCandidate(candidate) {
    if (!candidate || typeof candidate.output !== "string") {
      return { action: "idle", reason: "invalid_policy_recipe_target" };
    }
    const item = bot && bot.registry && bot.registry.itemsByName
      ? bot.registry.itemsByName[candidate.output]
      : null;
    if (!item || item.id !== candidate.output_id || item.name !== candidate.output) {
      return { action: "idle", reason: "policy_recipe_target_changed" };
    }
    const table = nearestCraftingTable();
    const selected = recipeCandidateForItem(item, table);
    if (!selected) return { action: "idle", reason: "policy_recipe_no_longer_available" };
    return {
      action: "craft",
      reason: "policy_selected_recipe",
      ...selected,
      table
    };
  }

  function chooseDecision() {
    if (!bot || !bot.entity || !bot.inventory) {
      return { action: "idle", reason: "bot_not_ready" };
    }
    if (actionsThisRun >= maxActions) {
      return { action: "idle", reason: "craft_action_limit_reached" };
    }

    const table = nearestCraftingTable();
    const tableItem = itemStacks(bot).find(item => item && item.name === "crafting_table");
    if (!table && tableItem) {
      const placement = findSafeTablePlacement(bot);
      if (placement) {
        return {
          action: "place_crafting_table",
          reason: "crafting_table_needed_for_more_recipes",
          item: tableItem,
          placement
        };
      }
    }

    const candidates = recipeCandidates(table);
    if (candidates.length === 0) {
      return { action: "idle", reason: "no_safe_recipe_available" };
    }

    const firstTime = candidates
      .filter(candidate => !candidate.already_known)
      .sort((a, b) => a.priority - b.priority || a.output.localeCompare(b.output));
    if (firstTime.length > 0) {
      return {
        action: "craft",
        reason: "new_recipe_experiment",
        ...firstTime[0],
        table
      };
    }

    const useful = candidates
      .filter(candidate => {
        if (candidate.output.endsWith("_planks")) return candidate.current_count < 8;
        if (candidate.output === "sticks") return candidate.current_count < 4;
        if (candidate.output.endsWith("_pickaxe")) return candidate.current_count === 0;
        if (candidate.output.endsWith("_shovel")) return candidate.current_count === 0;
        return false;
      })
      .sort((a, b) => a.priority - b.priority || a.output.localeCompare(b.output));

    if (useful.length > 0) {
      return {
        action: "craft",
        reason: "useful_item_missing_or_low",
        ...useful[0],
        table
      };
    }

    return { action: "idle", reason: "no_new_or_useful_safe_recipe" };
  }

  function chooseDecisionForInputItem(itemName) {
    if (!bot || !bot.entity || !bot.inventory || !bot.registry || !bot.registry.itemsByName) {
      return { action: "idle", reason: "bot_not_ready" };
    }
    if (actionsThisRun >= maxActions) {
      return { action: "idle", reason: "craft_action_limit_reached" };
    }
    const input = bot.registry.itemsByName[itemName];
    if (!input || !Number.isInteger(input.id) || itemCount(bot, itemName) <= 0) {
      return { action: "idle", reason: "input_item_unavailable" };
    }
    const table = nearestCraftingTable();
    const related = recipeCandidates(table)
      .filter(candidate =>
        Array.isArray(candidate.recipe && candidate.recipe.ingredients) &&
        candidate.recipe.ingredients.some(ingredient =>
          ingredient && Number(ingredient.id) === input.id
        )
      )
      .sort((a, b) => a.priority - b.priority || a.output.localeCompare(b.output));
    if (!related.length) {
      return { action: "idle", reason: "no_available_recipe_uses_input_item" };
    }
    return {
      action: "craft",
      reason: "curiosity_input_item_experiment",
      ...related[0],
      table
    };
  }

  function availability() {
    if (Date.now() - availabilityCachedAt < 3000) return { ...availabilityCache };
    const visibleCandidates = candidates();
    availabilityCache = {
      available: visibleCandidates.length > 0,
      candidate_count: visibleCandidates.length,
      action: visibleCandidates.length > 0 ? "craft" : "idle",
      output: null,
      reason: visibleCandidates.length > 0 ? "craftable_recipe_candidates_visible" : "no_craftable_recipe_candidates"
    };
    availabilityCachedAt = Date.now();
    return { ...availabilityCache };
  }

  async function runCycle(trigger = "scheduled", plannedDecision = null) {
    if (busy) return { success: false, action: "idle", reason: "crafting_busy" };
    const decision = plannedDecision || (trigger === "user_command" ? chooseDecision() : null);
    if (!decision) return { success: false, action: "idle", reason: "neural_recipe_target_required" };
    recordEvent("crafting_decision", {
      trigger,
      action: decision.action,
      reason: decision.reason,
      output: decision.output || null
    });

    if (decision.action === "idle") {
      recordEvent("crafting_idle", { reason: decision.reason });
      return { success: false, action: "idle", reason: decision.reason };
    }

    busy = true;
    try {
      if (decision.action === "place_crafting_table") {
        const previousHeld = bot.heldItem || null;
        const before = itemCount(bot, "crafting_table");
        await bot.equip(decision.item, "hand");
        await bot.placeBlock(decision.placement.support, decision.placement.face);

        const placed = bot.blockAt(decision.placement.target);
        const verified = Boolean(placed && placed.name === "crafting_table");
        const result = {
          success: verified,
          action: "place_crafting_table",
          reason: verified ? "crafting_table_placed" : "placement_not_verified",
          position: {
            x: decision.placement.target.x,
            y: decision.placement.target.y,
            z: decision.placement.target.z
          },
          inventory_count_before: before,
          inventory_count_after: itemCount(bot, "crafting_table")
        };

        if (previousHeld) {
          const current = itemStacks(bot).find(item =>
            item && item.slot === previousHeld.slot && item.type === previousHeld.type
          );
          if (current) await bot.equip(current, "hand");
        } else if (typeof bot.unequip === "function") {
          await bot.unequip("hand");
        }

        recordEvent(verified ? "crafting_table_placed" : "crafting_table_place_failed", result);
        if (verified) {
          memory.actionsCompleted += 1;
          actionsThisRun += 1;
          saveMemory();
        }
        return result;
      }

      const before = itemCount(bot, decision.output);
      recordEvent("crafting_started", {
        output: decision.output,
        output_id: decision.output_id,
        reason: decision.reason,
        requires_table: Boolean(decision.recipe && decision.recipe.requiresTable)
      });

      await bot.craft(decision.recipe, 1, decision.table || null);

      const after = itemCount(bot, decision.output);
      const verified = after > before;
      const result = {
        success: verified,
        action: "craft",
        output: decision.output,
        reason: verified ? "craft_verified" : "output_not_verified",
        count_before: before,
        count_after: after
      };

      if (verified) {
        if (!memory.craftedOutputs.includes(decision.output)) {
          memory.craftedOutputs.push(decision.output);
        }
        memory.actionsCompleted += 1;
        actionsThisRun += 1;
        saveMemory();
      }

      recordEvent(verified ? "crafting_verified" : "crafting_unverified", result);
      return result;
    } catch (error) {
      const result = {
        success: false,
        action: decision.action,
        output: decision.output || null,
        reason: "crafting_action_failed",
        message: error && error.message ? error.message : String(error)
      };
      recordEvent("crafting_failed", result);
      return result;
    } finally {
      busy = false;
      availabilityCachedAt = 0;
    }
  }

  loadMemory();

  return {
    chooseDecision,
    candidates,
    decisionForCandidate,
    chooseDecisionForInputItem,
    availability,
    runCycle,
    get busy() {
      return busy;
    },
    get actionsCompleted() {
      return actionsThisRun;
    },
    summary() {
      return {
        crafted_outputs: [...memory.craftedOutputs],
        actions_completed_total: memory.actionsCompleted,
        actions_this_run: actionsThisRun,
        max_actions_per_run: maxActions
      };
    }
  };
}

module.exports = {
  createCraftingAutonomy,
  findSafeTablePlacement,
  isSafeCraftOutput
};
