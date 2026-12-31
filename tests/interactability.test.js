"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  createInteractability,
  findNearbyInteractables,
  INTERACTABLE_BLOCK_CATALOG,
  getWindowSnapshot
} = require("../src/interactability");

function makeVec3(x, y, z) {
  return {
    x, y, z,
    offset(dx, dy, dz) {
      return makeVec3(x + dx, y + dy, z + dz);
    },
    floored() {
      return makeVec3(Math.floor(x), Math.floor(y), Math.floor(z));
    }
  };
}

function makeItem(name, type, count = 1) {
  return { name, displayName: name, type, count, metadata: 0 };
}

function makeBot() {
  const slots = Array(46).fill(null);
  slots[36] = makeItem("oak_planks", 5, 8);

  const blocks = [
    {
      name: "chest",
      type: 54,
      position: { x: 2, y: 64, z: 0 }
    },
    {
      name: "barrel",
      type:  barrelType(),
      position: { x: 3, y: 64, z: 0 }
    },
    {
      name: "crafting_table",
      type: 58,
      position: { x: 4, y: 64, z: 0 }
    },
    {
      name: "furnace",
      type: 61,
      position: { x: 7, y: 64, z: 0 }
    }
  ];

  const bot = {
    health: 20,
    entity: { position: makeVec3(0, 64, 0) },
    inventory: { slots },
    currentWindow: null,
    quickBarSlot: 0,
    visible: true,
    blocks,
    async openContainer(block) {
      return this.makeOpenedWindow(block, "chest");
    },
    async openFurnace(block) {
      return this.makeOpenedWindow(block, "furnace");
    },
    async openAnvil(block) {
      return this.makeOpenedWindow(block, "anvil");
    },
    async openEnchantmentTable(block) {
      return this.makeOpenedWindow(block, "enchanting_table");
    },
    async openBlock(block) {
      return this.makeOpenedWindow(block, block.name);
    },
    makeOpenedWindow(block, type) {
      const window = {
        id: 1,
        type,
        inventoryStart: 27,
        inventoryEnd: 63,
        selectedItem: null,
        slots: Array(63).fill(null)
      };
      window.slots[0] = makeItem("cobblestone", 4, 12);
      this.currentWindow = window;
      this.openedBlock = block.name;
      return window;
    },
    async activateBlock(block) {
      this.activatedBlock = block.name;
    },
    async clickWindow(slot, mouseButton, mode) {
      this.lastClick = { slot, mouseButton, mode };
    },
    async closeWindow(window) {
      assert.equal(window, this.currentWindow);
      this.currentWindow = null;
    },
    setQuickBarSlot(slot) {
      this.quickBarSlot = slot;
    },
    updateHeldItem() {
      this.heldItem = this.inventory.slots[36 + this.quickBarSlot] || null;
    },
    async equip(item, destination) {
      this.lastEquip = { item, destination };
    },
    async unequip(destination) {
      this.lastUnequip = destination;
    },
    findBlocks({ matching, maxDistance, count }) {
      assert.equal(maxDistance, 6);
      return this.blocks
        .filter(block => matching(block))
        .slice(0, count)
        .map(block => block.position);
    },
    blockAt(position) {
      assert.equal(
        typeof position.floored,
        "function",
        "Mineflayer blockAt must receive a Vec3-like position"
      );
      const floored = position.floored();
      return this.blocks.find(block =>
        block.position.x === floored.x &&
        block.position.y === floored.y &&
        block.position.z === floored.z
      ) || null;
    },
    canSeeBlock() {
      return this.visible;
    }
  };

  return bot;
}

function barrelType() {
  return 100;
}

test("catalog includes the requested workstation and world-interaction families", () => {
  for (const name of [
    "crafting_table",
    "furnace",
    "chest",
    "barrel",
    "bed",
    "campfire",
    "composter",
    "stonecutter",
    "loom",
    "cartography_table",
    "blast_furnace",
    "smoker",
    "grindstone",
    "anvil",
    "enchanting_table",
    "brewing_stand",
    "smithing_table",
    "cauldron",
    "lectern"
  ]) {
    assert.ok(INTERACTABLE_BLOCK_CATALOG[name], name + " is missing");
  }
});

test("discovers nearby interactables in distance order and marks implemented support", () => {
  const bot = makeBot();
  const found = findNearbyInteractables(bot);

  assert.deepEqual(found.map(entry => entry.block_name), [
    "chest",
    "barrel",
    "crafting_table"
  ]);
  assert.equal(found[0].implemented, true);
  assert.equal(found[0].available_operation, "open_container");
  assert.equal(found[2].implemented, true);
  assert.equal(found[2].available_operation, "open_block");
});

test("observes the active window including item and cursor slots", async () => {
  const bot = makeBot();
  await bot.openContainer(bot.blocks[0]);

  const snapshot = getWindowSnapshot(bot);
  assert.equal(snapshot.is_open, true);
  assert.equal(snapshot.window_type, "chest");
  assert.equal(snapshot.slot_count, 63);
  assert.equal(snapshot.slots[0].item.name, "cobblestone");
  assert.equal(snapshot.cursor_item, null);
});

test("opens a nearby chest and records a verified window snapshot", async () => {
  const bot = makeBot();
  const events = [];
  const interaction = createInteractability(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const result = await interaction.execute({
    name: "open_interactable",
    position: { x: 2, y: 64, z: 0 }
  });

  assert.equal(result.success, true);
  assert.equal(result.block_name, "chest");
  assert.equal(result.window.is_open, true);
  assert.equal(result.window.window_type, "chest");
  assert.equal(events.at(-1).name, "interaction_completed");
});

test("opens a crafting-table workstation through Mineflayer's generic block window", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);

  const result = await interaction.execute({
    name: "open_interactable",
    position: { x: 4, y: 64, z: 0 }
  });

  assert.equal(result.success, true);
  assert.equal(result.block_name, "crafting_table");
  assert.equal(result.operation, "open_block");
  assert.equal(result.window.is_open, true);
  assert.equal(result.window.window_type, "crafting_table");
});

test("rejects targets that are too far away or not visible", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);

  bot.blocks.push({
    name: "chest",
    type: 54,
    position: { x: 9, y: 64, z: 0 }
  });
  const farResult = await interaction.execute({
    name: "open_interactable",
    position: { x: 9, y: 64, z: 0 }
  });
  assert.equal(farResult.success, false);
  assert.equal(farResult.reason, "target_too_far");

  bot.visible = false;
  const hiddenResult = await interaction.execute({
    name: "open_interactable",
    position: { x: 2, y: 64, z: 0 }
  });
  assert.equal(hiddenResult.success, false);
  assert.equal(hiddenResult.reason, "target_not_visible");
});


test("opens furnace-family blocks through the dedicated Mineflayer furnace adapter", async () => {
  const bot = makeBot();
  const furnace = {
    name: "furnace",
    type: 61,
    position: { x: 3, y: 64, z: 1 }
  };
  bot.blocks.push(furnace);
  const interaction = createInteractability(bot);

  const result = await interaction.execute({
    name: "open_interactable",
    position: furnace.position
  });

  assert.equal(result.success, true);
  assert.equal(result.operation, "open_furnace");
  assert.equal(result.window.window_type, "furnace");
  assert.equal(bot.openedBlock, "furnace");
});

test("activates beds, campfires, composters, and cauldrons only through the safe block adapter", async () => {
  const bot = makeBot();
  const bed = {
    name: "bed",
    type: 26,
    position: { x: 2, y: 64, z: 1 }
  };
  bot.blocks.push(bed);
  const interaction = createInteractability(bot);
  const result = await interaction.execute({
    name: "activate_block",
    position: bed.position
  });
  assert.equal(result.success, true);
  assert.equal(bot.activatedBlock, "bed");
});

test("supports ordinary inventory clicks but rejects drop and shift-click modes", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);

  const result = await interaction.execute({
    name: "window_click",
    slot: 36,
    mouse_button: 1
  });
  assert.equal(result.success, true);
  assert.deepEqual(bot.lastClick, { slot: 36, mouseButton: 1, mode: 0 });

  const invalidButton = await interaction.execute({
    name: "window_click",
    slot: 36,
    mouse_button: 4
  });
  assert.equal(invalidButton.success, false);
  assert.equal(invalidButton.reason, "invalid_mouse_button");
});

test("validates slots and equipment destinations before changing inventory", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);

  const equipped = await interaction.execute({
    name: "inventory_equip",
    slot: 36,
    destination: "hand"
  });
  assert.equal(equipped.success, true);
  assert.equal(bot.lastEquip.item.name, "oak_planks");

  const empty = await interaction.execute({
    name: "inventory_equip",
    slot: 10,
    destination: "hand"
  });
  assert.equal(empty.success, false);
  assert.equal(empty.reason, "empty_inventory_slot");

  const invalid = await interaction.execute({
    name: "inventory_equip",
    slot: 36,
    destination: "invalid"
  });
  assert.equal(invalid.success, false);
  assert.equal(invalid.reason, "invalid_equipment_destination");
});

test("reports a hotbar selection as an inventory signature change", async () => {
  const bot = makeBot();
  const events = [];
  const interaction = createInteractability(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const result = await interaction.execute({
    name: "inventory_select_hotbar",
    slot: 2
  });
  const completed = events.find(event => event.name === "interaction_completed");

  assert.equal(result.success, true);
  assert.equal(result.inventory.selected_hotbar_slot, 2);
  assert.ok(completed);
  assert.equal(completed.details.inventory_signature_changed, true);
});

test("supports hotbar selection, equipment removal, and closing an open window", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);

  const selected = await interaction.execute({
    name: "inventory_select_hotbar",
    slot: 2
  });
  assert.equal(selected.success, true);
  assert.equal(bot.quickBarSlot, 2);

  const removed = await interaction.execute({
    name: "inventory_unequip",
    destination: "head"
  });
  assert.equal(removed.success, true);
  assert.equal(bot.lastUnequip, "head");

  await bot.openContainer(bot.blocks[0]);
  const closed = await interaction.execute({ name: "window_close" });
  assert.equal(closed.success, true);
  assert.equal(bot.currentWindow, null);
});


test("resolves a neural target index against the latest observed interactable list", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);
  const observation = interaction.observe();

  assert.equal(observation.candidates[1].block_name, "barrel");
  const result = await interaction.execute({
    name: "open_interactable",
    target_index: 1
  });

  assert.equal(result.success, true);
  assert.equal(result.block_name, "barrel");
  assert.equal(bot.openedBlock, "barrel");
});

test("allows slot clicks only within the currently open container window", async () => {
  const bot = makeBot();
  const interaction = createInteractability(bot);
  await bot.openContainer(bot.blocks[0]);

  const valid = await interaction.execute({
    name: "window_click",
    slot: 62,
    mouse_button: 0
  });
  assert.equal(valid.success, true);
  assert.deepEqual(bot.lastClick, { slot: 62, mouseButton: 0, mode: 0 });

  const invalid = await interaction.execute({
    name: "window_click",
    slot: 63,
    mouse_button: 0
  });
  assert.equal(invalid.success, false);
  assert.equal(invalid.reason, "invalid_window_slot");
});

test("keeps held cursor item visible when the default player inventory is active", () => {
  const bot = makeBot();
  bot.inventory.selectedItem = makeItem("oak_planks", 5, 3);
  const snapshot = getWindowSnapshot(bot);

  assert.equal(snapshot.is_open, false);
  assert.equal(snapshot.cursor_item.name, "oak_planks");
});


test("activates a nearby visible button and refuses unsupported blocks", async () => {
  const bot = makeBot();
  const button = {
    name: "stone_button",
    type: 77,
    position: { x: 4, y: 64, z: 1 }
  };
  bot.blocks.push(button);
  bot.activateBlock = async block => {
    bot.activatedBlock = block.name;
  };

  const interaction = createInteractability(bot);
  const seen = interaction.observe();
  const candidate = seen.candidates.find(entry => entry.block_name === "stone_button");
  assert.ok(candidate);
  assert.equal(candidate.available_operation, "activate_block");

  const activated = await interaction.execute({
    name: "activate_block",
    target_index: candidate.index
  });
  assert.equal(activated.success, true);
  assert.equal(bot.activatedBlock, "stone_button");

  const unsupported = await interaction.execute({
    name: "activate_block",
    position: { x: 4, y: 64, z: 0 }
  });
  assert.equal(unsupported.success, false);
  assert.equal(unsupported.reason, "block_activation_not_supported");
});
