"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  createInventorySnapshot,
  countFoodItems,
  inventorySignature,
  isFoodItem,
  slotDescriptor
} = require("../src/inventory_perception");

test("maps all player inventory areas including crafting, armor, hotbar, and offhand", () => {
  assert.deepEqual(slotDescriptor(0), { area: "crafting_output", label: "crafting_output" });
  assert.deepEqual(slotDescriptor(1), { area: "crafting_grid", position: 0 });
  assert.deepEqual(slotDescriptor(4), { area: "crafting_grid", position: 3 });
  assert.deepEqual(slotDescriptor(5), { area: "armor", label: "helmet" });
  assert.deepEqual(slotDescriptor(6), { area: "armor", label: "chestplate" });
  assert.deepEqual(slotDescriptor(7), { area: "armor", label: "leggings" });
  assert.deepEqual(slotDescriptor(8), { area: "armor", label: "boots" });
  assert.deepEqual(slotDescriptor(9), { area: "main_inventory", row: 0, column: 0 });
  assert.deepEqual(slotDescriptor(35), { area: "main_inventory", row: 2, column: 8 });
  assert.deepEqual(slotDescriptor(36), { area: "hotbar", position: 0 });
  assert.deepEqual(slotDescriptor(44), { area: "hotbar", position: 8 });
  assert.deepEqual(slotDescriptor(45), { area: "offhand", label: "offhand" });
});

test("captures all 46 slots and totals without losing empty-slot information", () => {
  const slots = Array(46).fill(null);
  slots[1] = { name: "oak_planks", displayName: "Oak Planks", count: 4, type: 1, metadata: 0 };
  slots[5] = { name: "leather_helmet", count: 1, type: 2 };
  slots[36] = { name: "stick", count: 2, type: 3 };
  slots[45] = { name: "torch", count: 8, type: 4 };

  const bot = {
    inventory: { slots },
    heldItem: slots[36],
    quickBarSlot: 0
  };

  const snapshot = createInventorySnapshot(bot);

  assert.equal(snapshot.slots.length, 46);
  assert.equal(snapshot.crafting.grid[0].item.name, "oak_planks");
  assert.equal(snapshot.equipment.helmet.name, "leather_helmet");
  assert.equal(snapshot.equipment.offhand.name, "torch");
  assert.equal(snapshot.equipment.main_hand.name, "stick");
  assert.equal(snapshot.totals.oak_planks, 4);
  assert.equal(snapshot.totals.torch, 8);
  assert.equal(snapshot.slots[10].item, null);
  assert.equal(inventorySignature(snapshot), inventorySignature(snapshot));
});

test("detects food from the versioned Minecraft registry, including new item names", () => {
  const registry = {
    foodsByName: {
      unfamiliar_mod_food: { foodPoints: 7, saturation: 8.4 }
    }
  };
  const food = { name: "unfamiliar_mod_food", count: 2, slot: 9 };
  assert.equal(isFoodItem(food, registry), true);
  assert.equal(isFoodItem({ name: "stone", count: 1 }, registry), false);

  const slots = Array(46).fill(null);
  slots[9] = food;
  const snapshot = createInventorySnapshot({
    registry,
    inventory: { slots },
    heldItem: null
  });
  assert.equal(snapshot.slots[9].item.is_food, true);
  assert.equal(snapshot.slots[9].item.food_points, 7);
  assert.equal(snapshot.slots[9].item.food_saturation, 8.4);
});

test("counts registry-recognized food across stacks without a hard-coded name list", () => {
  const registry = {
    foodsByName: {
      bread: { foodPoints: 5 },
      unfamiliar_mod_food: { foodPoints: 7 }
    }
  };
  const items = [
    { name: "bread", count: 3 },
    { name: "unfamiliar_mod_food", count: 2 },
    { name: "stone", count: 64 },
    { name: "bread", count: 0 },
    { name: "bread", count: -4 },
    { name: "bread", count: NaN },
    { name: "bread", count: "4" },
    null
  ];

  assert.equal(countFoodItems(items, registry), 5);
});

test("food counting safely handles missing inventory or registry metadata", () => {
  const registry = { foodsByName: { bread: { foodPoints: 5 } } };
  assert.equal(countFoodItems(null, registry), 0);
  assert.equal(countFoodItems([], registry), 0);
  assert.equal(countFoodItems([{ name: "bread", count: 2 }], null), 0);
  assert.equal(countFoodItems([{ name: "bread", count: 2 }], {}), 0);
});

test("inventory signatures change when equipment metadata or enchantments change", () => {
  const base = {
    selected_hotbar_slot: 0,
    slots: [{
      slot: 36,
      item: {
        name: "iron_pickaxe",
        type: 257,
        count: 1,
        metadata: 0,
        durability_used: 12,
        max_durability: 250,
        is_food: false,
        food_points: null,
        food_saturation: null,
        enchantments: [{ id: 32, level: 1 }]
      }
    }]
  };
  const unchanged = structuredClone(base);
  const changed = structuredClone(base);
  changed.slots[0].item.enchantments[0].level = 2;

  assert.equal(inventorySignature(base), inventorySignature(unchanged));
  assert.notEqual(inventorySignature(base), inventorySignature(changed));
});
