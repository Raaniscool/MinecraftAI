"use strict";

const { createInventorySnapshot, inventorySignature, cleanItem } = require("./inventory_perception");

const MAX_INTERACTABLES = 8;
const SCAN_DISTANCE = 6;
const OPEN_DISTANCE = 4.5;
const MAX_WINDOW_SLOTS = 90;

const INTERACTABLE_BLOCK_CATALOG = Object.freeze({
  crafting_table: { group: "crafting", implemented: true, operation: "open_block" },
  furnace: { group: "processing", implemented: true, operation: "open_furnace" },
  chest: { group: "storage", implemented: true, operation: "open_container" },
  trapped_chest: { group: "storage", implemented: true, operation: "open_container" },
  barrel: { group: "storage", implemented: true, operation: "open_container" },
  bed: { group: "world", implemented: true, operation: "activate_block" },
  campfire: { group: "processing", implemented: true, operation: "activate_block" },
  composter: { group: "world", implemented: true, operation: "activate_block" },
  stonecutter: { group: "workstation", implemented: true, operation: "open_block" },
  loom: { group: "workstation", implemented: true, operation: "open_block" },
  cartography_table: { group: "workstation", implemented: true, operation: "open_block" },
  blast_furnace: { group: "processing", implemented: true, operation: "open_furnace" },
  smoker: { group: "processing", implemented: true, operation: "open_furnace" },
  grindstone: { group: "workstation", implemented: true, operation: "open_block" },
  anvil: { group: "workstation", implemented: true, operation: "open_anvil" },
  enchanting_table: { group: "workstation", implemented: true, operation: "open_enchantment_table" },
  brewing_stand: { group: "processing", implemented: true, operation: "open_block" },
  smithing_table: { group: "workstation", implemented: true, operation: "open_block" },
  cauldron: { group: "world", implemented: true, operation: "activate_block" },
  lectern: { group: "world", implemented: true, operation: "open_block" }
});

const EQUIPMENT_DESTINATIONS = Object.freeze([
  "hand",
  "head",
  "torso",
  "legs",
  "feet",
  "off-hand"
]);

const INTERACTION_ACTIONS = Object.freeze([
  "inventory_select_hotbar",
  "inventory_equip",
  "inventory_unequip",
  "open_interactable",
  "activate_block",
  "window_click",
  "window_close"
]);

function catalogForBlockName(name) {
  const value = String(name || "").toLowerCase();
  const exact = INTERACTABLE_BLOCK_CATALOG[value];
  if (exact) return exact;
  if (
    value === "lever" ||
    value === "note_block" ||
    value === "bell" ||
    /_button$/.test(value) ||
    /_door$/.test(value) ||
    /_trapdoor$/.test(value) ||
    /_fence_gate$/.test(value)
  ) {
    return { group: "redstone", implemented: true, operation: "activate_block" };
  }
  return null;
}

function finiteNumber(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

function distanceBetween(a, b) {
  const dx = finiteNumber(a && a.x) - finiteNumber(b && b.x);
  const dy = finiteNumber(a && a.y) - finiteNumber(b && b.y);
  const dz = finiteNumber(a && a.z) - finiteNumber(b && b.z);
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

function normalizePosition(position) {
  if (!position) return null;
  const x = Number(position.x);
  const y = Number(position.y);
  const z = Number(position.z);
  if (![x, y, z].every(Number.isFinite)) return null;
  return {
    x: Math.floor(x),
    y: Math.floor(y),
    z: Math.floor(z)
  };
}

function toBlockVector(bot, position) {
  const origin = bot && bot.entity && bot.entity.position;
  if (!origin || typeof origin.offset !== "function" || !position) return position;

  // Mineflayer's blockAt expects a Vec3, not the plain JSON-safe position
  // objects used in observations and action payloads.
  return origin.offset(
    finiteNumber(position.x) - finiteNumber(origin.x),
    finiteNumber(position.y) - finiteNumber(origin.y),
    finiteNumber(position.z) - finiteNumber(origin.z)
  );
}

function getWindowSnapshot(bot) {
  const window = bot && bot.currentWindow;
  if (!window) {
    const inventory = bot && bot.inventory;
    return {
      is_open: false,
      window_id: null,
      window_type: null,
      slot_count: 0,
      cursor_item: cleanItem(inventory && inventory.selectedItem
        ? inventory.selectedItem
        : null),
      slots: []
    };
  }

  const sourceSlots = Array.isArray(window.slots) ? window.slots : [];
  const slotCount = Math.min(sourceSlots.length, MAX_WINDOW_SLOTS);
  const slots = [];

  for (let slot = 0; slot < slotCount; slot += 1) {
    slots.push({
      slot,
      item: cleanItem(sourceSlots[slot] || null)
    });
  }

  return {
    is_open: true,
    window_id: Number.isFinite(Number(window.id)) ? Number(window.id) : null,
    window_type: typeof window.type === "string" ? window.type : "unknown",
    slot_count: slotCount,
    inventory_start: Number.isInteger(window.inventoryStart)
      ? window.inventoryStart
      : null,
    inventory_end: Number.isInteger(window.inventoryEnd)
      ? window.inventoryEnd
      : null,
    cursor_item: cleanItem(window.selectedItem || null),
    slots
  };
}

function findNearbyInteractables(bot, options = {}) {
  if (
    !bot ||
    !bot.entity ||
    !bot.entity.position ||
    typeof bot.findBlocks !== "function" ||
    typeof bot.blockAt !== "function"
  ) {
    return [];
  }

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(1, Math.min(SCAN_DISTANCE, Number(options.maxDistance)))
    : SCAN_DISTANCE;
  const maxCount = Number.isInteger(options.maxCount)
    ? Math.max(1, Math.min(32, options.maxCount))
    : MAX_INTERACTABLES;

  const positions = bot.findBlocks({
    matching: block => Boolean(block && catalogForBlockName(block.name)),
    maxDistance,
    count: 64
  });

  if (!Array.isArray(positions)) return [];

  const origin = bot.entity.position;
  const seen = new Set();
  return positions
    .map(position => {
      const normalized = normalizePosition(position);
      if (!normalized) return null;
      const key = normalized.x + "," + normalized.y + "," + normalized.z;
      if (seen.has(key)) return null;
      seen.add(key);

      const block = bot.blockAt(toBlockVector(bot, normalized));
      const catalog = block && catalogForBlockName(block.name);
      if (!block || !catalog) return null;

      const distance = distanceBetween(block.position || normalized, origin);
      if (distance > maxDistance) return null;
      if (
        typeof bot.canSeeBlock === "function" &&
        !bot.canSeeBlock(block)
      ) return null;

      return {
        block_name: block.name,
        block_type: Number.isFinite(Number(block.type)) ? Number(block.type) : null,
        group: catalog.group,
        implemented: catalog.implemented,
        available_operation: catalog.operation || null,
        position: normalized,
        distance: Number(distance.toFixed(2))
      };
    })
    .filter(Boolean)
    .sort((a, b) => a.distance - b.distance)
    .slice(0, maxCount)
    .map((candidate, index) => ({ index, ...candidate }));
}

function createInteractability(bot, options = {}) {
  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  let busy = false;
  let latestCandidates = [];

  function observe() {
    latestCandidates = findNearbyInteractables(bot);
    return {
      candidates: latestCandidates,
      window: getWindowSnapshot(bot)
    };
  }

  function getInventorySnapshot() {
    return createInventorySnapshot(bot);
  }

  function reject(action, reason, details = {}) {
    const result = { success: false, action, reason, ...details };
    recordEvent("interaction_rejected", result);
    return result;
  }

  async function execute(action = {}) {
    const name = typeof action.name === "string" ? action.name : "";
    if (!INTERACTION_ACTIONS.includes(name)) {
      return reject(name || "unknown", "unsupported_action");
    }
    if (busy) return reject(name, "interaction_busy");
    if (!bot || !bot.entity || Number(bot.health) <= 0) {
      return reject(name, "bot_not_ready");
    }

    busy = true;
    const before = {
      inventory: getInventorySnapshot(),
      window: getWindowSnapshot(bot)
    };

    try {
      let details = {};

      if (name === "inventory_select_hotbar") {
        const slot = Number(action.slot);
        if (!Number.isInteger(slot) || slot < 0 || slot > 8) {
          return reject(name, "invalid_hotbar_slot", { slot: action.slot });
        }
        if (typeof bot.setQuickBarSlot !== "function") {
          return reject(name, "hotbar_selection_unavailable");
        }
        bot.setQuickBarSlot(slot);
        if (typeof bot.updateHeldItem === "function") bot.updateHeldItem();
        details = { slot };
      } else if (name === "inventory_equip") {
        const slot = Number(action.slot);
        const destination = action.destination;
        if (!Number.isInteger(slot) || slot < 0 || slot > 45) {
          return reject(name, "invalid_inventory_slot", { slot: action.slot });
        }
        if (!EQUIPMENT_DESTINATIONS.includes(destination)) {
          return reject(name, "invalid_equipment_destination", { destination });
        }
        const item = bot.inventory && bot.inventory.slots
          ? bot.inventory.slots[slot]
          : null;
        if (!item) return reject(name, "empty_inventory_slot", { slot });
        if (typeof bot.equip !== "function") {
          return reject(name, "equip_unavailable");
        }
        await bot.equip(item, destination);
        details = { slot, destination, item_name: item.name || "unknown" };
      } else if (name === "inventory_unequip") {
        const destination = action.destination;
        if (!EQUIPMENT_DESTINATIONS.includes(destination)) {
          return reject(name, "invalid_equipment_destination", { destination });
        }
        if (typeof bot.unequip !== "function") {
          return reject(name, "unequip_unavailable");
        }
        await bot.unequip(destination);
        details = { destination };
      } else if (name === "open_interactable") {
        const candidate = Number.isInteger(action.target_index)
          ? latestCandidates.find(entry => entry.index === action.target_index)
          : null;
        const targetPosition = normalizePosition(
          action.position || (candidate && candidate.position)
        );
        if (!targetPosition) {
          return reject(name, "invalid_target_position", {
            target_index: action.target_index
          });
        }
        if (bot.currentWindow) {
          return reject(name, "window_already_open");
        }

        const block = bot.blockAt(toBlockVector(bot, targetPosition));
        if (!block || !catalogForBlockName(block.name)) {
          return reject(name, "target_not_interactable", {
            position: targetPosition
          });
        }
        const catalog = INTERACTABLE_BLOCK_CATALOG[block.name];
        if (!catalog.implemented || ![
          "open_container",
          "open_block",
          "open_furnace",
          "open_anvil",
          "open_enchantment_table"
        ].includes(catalog.operation)) {
          return reject(name, "interaction_not_implemented", {
            block_name: block.name,
            group: catalog.group
          });
        }
        const distance = distanceBetween(block.position || targetPosition, bot.entity.position);
        if (distance > OPEN_DISTANCE) {
          return reject(name, "target_too_far", {
            block_name: block.name,
            distance: Number(distance.toFixed(2))
          });
        }
        if (
          typeof bot.canSeeBlock === "function" &&
          !bot.canSeeBlock(block)
        ) {
          return reject(name, "target_not_visible", { block_name: block.name });
        }
        let openedWindow = null;
        if (catalog.operation === "open_container") {
          if (typeof bot.openContainer !== "function") {
            return reject(name, "container_open_unavailable");
          }
          openedWindow = await bot.openContainer(block);
        } else if (catalog.operation === "open_furnace") {
          if (typeof bot.openFurnace !== "function") {
            return reject(name, "furnace_open_unavailable");
          }
          openedWindow = await bot.openFurnace(block);
        } else if (catalog.operation === "open_anvil") {
          if (typeof bot.openAnvil !== "function") {
            return reject(name, "anvil_open_unavailable");
          }
          openedWindow = await bot.openAnvil(block);
        } else if (catalog.operation === "open_enchantment_table") {
          if (typeof bot.openEnchantmentTable !== "function") {
            return reject(name, "enchantment_table_open_unavailable");
          }
          openedWindow = await bot.openEnchantmentTable(block);
        } else if (catalog.operation === "open_block") {
          if (typeof bot.openBlock !== "function") {
            return reject(name, "workstation_open_unavailable");
          }
          openedWindow = await bot.openBlock(block);
        }
        details = {
          block_name: block.name,
          position: targetPosition,
          operation: catalog.operation,
          window_type: openedWindow && typeof openedWindow.type === "string"
            ? openedWindow.type
            : "unknown"
        };
      } else if (name === "activate_block") {
        const candidate = Number.isInteger(action.target_index)
          ? latestCandidates.find(entry => entry.index === action.target_index)
          : null;
        const targetPosition = normalizePosition(
          action.position || (candidate && candidate.position)
        );
        if (!targetPosition) {
          return reject(name, "invalid_target_position", {
            target_index: action.target_index
          });
        }
        if (bot.currentWindow) return reject(name, "window_already_open");
        const block = bot.blockAt(toBlockVector(bot, targetPosition));
        const catalog = block && catalogForBlockName(block.name);
        if (!block || !catalog || !catalog.implemented || catalog.operation !== "activate_block") {
          return reject(name, "block_activation_not_supported", {
            position: targetPosition,
            block_name: block && block.name ? block.name : null
          });
        }
        const distance = distanceBetween(block.position || targetPosition, bot.entity.position);
        if (distance > OPEN_DISTANCE) {
          return reject(name, "target_too_far", {
            block_name: block.name,
            distance: Number(distance.toFixed(2))
          });
        }
        if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(block)) {
          return reject(name, "target_not_visible", { block_name: block.name });
        }
        if (typeof bot.activateBlock !== "function") {
          return reject(name, "block_activation_unavailable");
        }
        await bot.activateBlock(block);
        details = {
          block_name: block.name,
          position: targetPosition,
          distance: Number(distance.toFixed(2)),
          operation: "activate_block"
        };
      } else if (name === "window_click") {
        const slot = Number(action.slot);
        const mouseButton = Number(action.mouse_button);
        const window = bot.currentWindow || bot.inventory;
        const slotCount = window && Array.isArray(window.slots)
          ? Math.min(window.slots.length, MAX_WINDOW_SLOTS)
          : 0;

        if (!Number.isInteger(slot) || slot < 0 || slot >= slotCount) {
          return reject(name, "invalid_window_slot", {
            slot: action.slot,
            slot_count: slotCount
          });
        }
        if (mouseButton !== 0 && mouseButton !== 1) {
          return reject(name, "invalid_mouse_button", {
            mouse_button: action.mouse_button
          });
        }
        if (typeof bot.clickWindow !== "function") {
          return reject(name, "window_click_unavailable");
        }

        // Only ordinary left/right clicks are exposed. Shift-click, drop,
        // number-key, and outside-window clicks are deliberately not exposed.
        await bot.clickWindow(slot, mouseButton, 0);
        details = {
          slot,
          mouse_button: mouseButton,
          window_type: bot.currentWindow && bot.currentWindow.type
            ? bot.currentWindow.type
            : "player_inventory"
        };
      } else if (name === "window_close") {
        const window = bot.currentWindow;
        if (!window) return reject(name, "no_open_window");
        if (typeof bot.closeWindow !== "function") {
          return reject(name, "window_close_unavailable");
        }
        await bot.closeWindow(window);
        details = { window_id: Number.isFinite(Number(window.id)) ? Number(window.id) : null };
      }

      const result = {
        success: true,
        action: name,
        ...details,
        inventory: getInventorySnapshot(),
        window: getWindowSnapshot(bot)
      };
      recordEvent("interaction_completed", {
        action: name,
        ...details,
        inventory_signature_changed:
          inventorySignature(before.inventory) !== inventorySignature(result.inventory),
        window_open: result.window.is_open
      });
      return result;
    } catch (error) {
      const result = {
        success: false,
        action: name,
        reason: "interaction_failed",
        message: error && error.message ? error.message : String(error)
      };
      recordEvent("interaction_failed", result);
      return result;
    } finally {
      busy = false;
    }
  }

  return {
    observe,
    execute,
    getInventorySnapshot,
    isBusy: () => busy
  };
}

module.exports = {
  EQUIPMENT_DESTINATIONS,
  INTERACTABLE_BLOCK_CATALOG,
  INTERACTION_ACTIONS,
  catalogForBlockName,
  MAX_INTERACTABLES,
  MAX_WINDOW_SLOTS,
  SCAN_DISTANCE,
  OPEN_DISTANCE,
  createInteractability,
  findNearbyInteractables,
  getWindowSnapshot
};
