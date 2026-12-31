"use strict";

const INVENTORY_SLOT_LAYOUT = Object.freeze([
  { start: 0, end: 0, area: "crafting_output", label: "crafting_output" },
  { start: 1, end: 4, area: "crafting_grid", label: "crafting_grid" },
  { start: 5, end: 5, area: "armor", label: "helmet" },
  { start: 6, end: 6, area: "armor", label: "chestplate" },
  { start: 7, end: 7, area: "armor", label: "leggings" },
  { start: 8, end: 8, area: "armor", label: "boots" },
  { start: 9, end: 35, area: "main_inventory", label: "main_inventory" },
  { start: 36, end: 44, area: "hotbar", label: "hotbar" },
  { start: 45, end: 45, area: "offhand", label: "offhand" }
]);

function slotDescriptor(slot) {
  for (const range of INVENTORY_SLOT_LAYOUT) {
    if (slot < range.start || slot > range.end) continue;

    if (range.area === "crafting_grid") {
      return {
        area: range.area,
        position: slot - 1
      };
    }

    if (range.area === "hotbar") {
      return {
        area: range.area,
        position: slot - 36
      };
    }

    if (range.area === "main_inventory") {
      return {
        area: range.area,
        row: Math.floor((slot - 9) / 9),
        column: (slot - 9) % 9
      };
    }

    return { area: range.area, label: range.label };
  }

  return { area: "other" };
}

function isFoodItem(item, registry = null) {
  if (!item || typeof item.name !== "string" || !registry) return false;
  const foodsByName = registry.foodsByName;
  if (!foodsByName || typeof foodsByName !== "object") return false;
  return Object.prototype.hasOwnProperty.call(foodsByName, item.name) &&
    Boolean(foodsByName[item.name] && typeof foodsByName[item.name] === "object");
}

function countFoodItems(items, registry = null) {
  if (!Array.isArray(items) || !registry) return 0;
  return items.reduce((total, item) => {
    if (!isFoodItem(item, registry)) return total;
    const count = item.count;
    if (
      typeof count !== "number" ||
      !Number.isFinite(count) ||
      count <= 0
    ) return total;
    return total + count;
  }, 0);
}

function cleanItem(item, registry = null) {
  if (!item || typeof item !== "object") return null;

  const result = {
    name: typeof item.name === "string" ? item.name : "unknown",
    display_name: typeof item.displayName === "string" ? item.displayName : null,
    count: Number.isFinite(Number(item.count)) ? Number(item.count) : 0,
    type: Number.isFinite(Number(item.type)) ? Number(item.type) : null,
    metadata: Number.isFinite(Number(item.metadata)) ? Number(item.metadata) : null,
    durability_used: Number.isFinite(Number(item.durabilityUsed))
      ? Number(item.durabilityUsed)
      : null,
    max_durability: Number.isFinite(Number(item.maxDurability))
      ? Number(item.maxDurability)
      : null,
    slot: Number.isInteger(item.slot) ? item.slot : null,
    is_food: isFoodItem(item, registry),
    food_points: registry && registry.foodsByName &&
      registry.foodsByName[item.name] &&
      Number.isFinite(Number(registry.foodsByName[item.name].foodPoints))
      ? Number(registry.foodsByName[item.name].foodPoints)
      : null,
    food_saturation: registry && registry.foodsByName &&
      registry.foodsByName[item.name] &&
      Number.isFinite(Number(registry.foodsByName[item.name].saturation))
      ? Number(registry.foodsByName[item.name].saturation)
      : null
  };

  if (Array.isArray(item.enchants) && item.enchants.length > 0) {
    result.enchantments = item.enchants.map(enchantment => ({
      id: Number.isFinite(Number(enchantment.id)) ? Number(enchantment.id) : null,
      level: Number.isFinite(Number(enchantment.lvl)) ? Number(enchantment.lvl) : null
    }));
  }

  return result;
}

function createInventorySnapshot(bot) {
  const inventory = bot && bot.inventory;
  const sourceSlots = inventory && Array.isArray(inventory.slots)
    ? inventory.slots
    : [];
  const registry = bot && bot.registry ? bot.registry : null;
  const slots = [];

  for (let slot = 0; slot <= 45; slot += 1) {
    const item = cleanItem(sourceSlots[slot] || null, registry);
    slots.push({
      slot,
      ...slotDescriptor(slot),
      item
    });
  }

  const totals = {};
  for (const entry of slots) {
    if (!entry.item) continue;
    totals[entry.item.name] = (totals[entry.item.name] || 0) + entry.item.count;
  }

  const equipment = {
    helmet: slots[5].item,
    chestplate: slots[6].item,
    leggings: slots[7].item,
    boots: slots[8].item,
    main_hand: bot && bot.heldItem ? cleanItem(bot.heldItem, registry) : null,
    offhand: slots[45].item
  };

  return {
    captured_at: new Date().toISOString(),
    slot_count: slots.length,
    selected_hotbar_slot: Number.isInteger(bot && bot.quickBarSlot)
      ? bot.quickBarSlot
      : null,
    crafting: {
      output: slots[0].item,
      grid: slots.slice(1, 5)
    },
    equipment,
    slots,
    totals
  };
}

function inventorySignature(snapshot) {
  if (!snapshot || !Array.isArray(snapshot.slots)) return "";
  return JSON.stringify({
    selected_hotbar_slot: snapshot.selected_hotbar_slot,
    slots: snapshot.slots.map(entry => [
      entry.slot,
      entry.item && entry.item.name,
      entry.item && entry.item.type,
      entry.item && entry.item.count,
      entry.item && entry.item.metadata,
      entry.item && entry.item.durability_used,
      entry.item && entry.item.max_durability,
      entry.item && entry.item.is_food,
      entry.item && entry.item.food_points,
      entry.item && entry.item.food_saturation,
      entry.item && entry.item.enchantments
    ])
  });
}

module.exports = {
  INVENTORY_SLOT_LAYOUT,
  cleanItem,
  createInventorySnapshot,
  countFoodItems,
  inventorySignature,
  isFoodItem,
  slotDescriptor
};
