"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");
const { Vec3 } = require("vec3");

const {
  buildCommonBlockCatalog,
  chooseAutonomousBreakTarget,
  createBlockAutonomy,
  findMarkerItem,
  findSafeMarkerPlacement,
  isSafeCommonBlock,
  isStoneStockItem
} = require("../src/block_autonomy");

function positionKey(position) {
  return [position.x, position.y, position.z].join(",");
}

function makeBlock(name, x, y, z, extra = {}) {
  return {
    name,
    position: new Vec3(x, y, z),
    boundingBox: "block",
    diggable: true,
    ...extra
  };
}

function makeBot(blocks = [], items = [], options = {}) {
  const world = new Map(blocks.map(block => [positionKey(block.position), block]));
  const registryNames = new Set([
    ...blocks.map(block => block.name),
    "oak_log",
    "stripped_oak_log",
    "oak_wood",
    "stripped_oak_wood",
    "oak_planks",
    "oak_button",
    "oak_pressure_plate",
    "oak_door",
    "pale_oak_log",
    "bamboo_block",
    "bamboo_mosaic",
    "stone",
    "polished_granite",
    "stone_bricks",
    "cobblestone",
    "dirt",
    "grass_block",
    "pink_petals",
    "leaf_litter",
    "chest"
  ]);

  const bot = {
    entity: {
      position: new Vec3(10.5, 64, -5.5),
      yaw: 0,
      pitch: 0
    },
    entities: {},
    registry: {
      blocksByName: Object.fromEntries([...registryNames].map(name => [name, { name }]))
    },
    inventory: {
      items: () => items
    },
    heldItem: null,
    findBlocks({ matching, maxDistance, count }) {
      return [...world.values()]
        .filter(block => matching(block))
        .filter(block => block.position.distanceTo(bot.entity.position) <= maxDistance)
        .sort((a, b) =>
          a.position.distanceTo(bot.entity.position) -
          b.position.distanceTo(bot.entity.position)
        )
        .slice(0, count)
        .map(block => block.position);
    },
    blockAt(position) {
      return world.get(positionKey(position)) || null;
    },
    canDigBlock(block) {
      return block.diggable !== false &&
        block.position.distanceTo(bot.entity.position) <= 5;
    },
    canSeeBlock(block) {
      return block.visible !== false;
    },
    async dig(block) {
      if (options.dig) return options.dig(block, world);
      world.set(positionKey(block.position), makeBlock(
        "air",
        block.position.x,
        block.position.y,
        block.position.z,
        { boundingBox: "empty" }
      ));
    },
    async equip(item) {
      bot.heldItem = item;
    },
    async unequip() {
      bot.heldItem = null;
    },
    async placeBlock(referenceBlock, faceVector) {
      if (options.placeBlock) {
        return options.placeBlock(referenceBlock, faceVector, world, bot);
      }
      const target = referenceBlock.position.plus(faceVector);
      world.set(positionKey(target), makeBlock(
        bot.heldItem.name,
        target.x,
        target.y,
        target.z
      ));
      bot.heldItem.count -= 1;
    },
    stopDigging() {
      if (options.stopDigging) options.stopDigging();
    }
  };

  return { bot, world };
}

test("builds a data-driven catalog for overworld wood families and common blocks", () => {
  const catalog = buildCommonBlockCatalog({
    oak_log: {},
    oak_wood: {},
    stripped_oak_wood: {},
    oak_planks: {},
    oak_button: {},
    oak_pressure_plate: {},
    oak_door: {},
    pale_oak_log: {},
    bamboo: {},
    bamboo_block: {},
    bamboo_mosaic: {},
    stone: {},
    polished_granite: {},
    stone_bricks: {},
    cobblestone: {},
    dirt: {},
    pink_petals: {},
    chest: {}
  });

  assert.equal(catalog.get("oak_log").category, "wood_raw");
  assert.equal(catalog.get("oak_wood").structural, true);
  assert.equal(catalog.get("stripped_oak_wood").structural, true);
  assert.equal(catalog.get("oak_planks").category, "wood_component");
  assert.equal(catalog.get("oak_button").structural, true);
  assert.equal(catalog.get("oak_pressure_plate").structural, true);
  assert.equal(catalog.get("pale_oak_log").category, "wood_raw");
  assert.equal(catalog.get("bamboo").category, "wood_raw");
  assert.equal(catalog.get("bamboo_block").structural, true);
  assert.equal(catalog.get("stone").category, "stone_raw");
  assert.equal(catalog.get("polished_granite").category, "stone_component");
  assert.equal(catalog.get("stone_bricks").structural, true);
  assert.equal(catalog.get("pink_petals").category, "ground_cover");
  assert.equal(catalog.has("chest"), false);
});

test("prioritizes nearby raw wood when wood inventory is below its target", () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const dirt = makeBlock("dirt", 10, 63, -4);
  const { bot } = makeBot([log, dirt]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  const decision = chooseAutonomousBreakTarget(bot, catalog, {
    minimumResourceCount: 8,
    searchDistance: 6
  });

  assert.equal(decision.action, "break");
  assert.equal(decision.intent, "gather_wood");
  assert.equal(decision.target.name, "oak_log");
});

test("does not choose structural wood components for automatic resource gathering", () => {
  const button = makeBlock("oak_button", 11, 63, -6);
  const { bot } = makeBot([button]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  const decision = chooseAutonomousBreakTarget(bot, catalog);
  assert.equal(decision, null);
  assert.equal(isSafeCommonBlock(bot, button, catalog), false);
});


test("counts raw stone separately from processed stone components", () => {
  assert.equal(isStoneStockItem("cobblestone"), true);
  assert.equal(isStoneStockItem("deepslate"), true);
  assert.equal(isStoneStockItem("stone_bricks"), false);
  assert.equal(isStoneStockItem("polished_granite"), false);
});

test("does not automatically dismantle processed stone building blocks", () => {
  const polished = makeBlock("polished_granite", 11, 63, -6);
  const bricks = makeBlock("stone_bricks", 10, 63, -4);
  const { bot } = makeBot([polished, bricks]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  assert.equal(isSafeCommonBlock(bot, polished, catalog), false);
  assert.equal(isSafeCommonBlock(bot, bricks, catalog), false);
  assert.equal(chooseAutonomousBreakTarget(bot, catalog), null);
});


test("avoids raw resource targets next to protected utility blocks", () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const chest = makeBlock("chest", 12, 63, -6);
  const { bot } = makeBot([log, chest]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  assert.equal(chooseAutonomousBreakTarget(bot, catalog), null);
});

test("only chooses stone when a compatible pickaxe is available", () => {
  const stone = makeBlock("stone", 11, 63, -6, { harvestTools: { "5": true } });
  const { bot } = makeBot([stone], [
    { name: "oak_planks", count: 8, type: 100, slot: 9 },
    { name: "dirt", count: 8, type: 101, slot: 10 }
  ]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  assert.equal(chooseAutonomousBreakTarget(bot, catalog), null);

  const pickaxe = { name: "wooden_pickaxe", count: 1, type: 5, slot: 11 };
  bot.inventory.items = () => [
    { name: "oak_planks", count: 8, type: 100, slot: 9 },
    { name: "dirt", count: 8, type: 101, slot: 10 },
    pickaxe
  ];

  const decision = chooseAutonomousBreakTarget(bot, catalog);
  assert.equal(decision.intent, "gather_stone");
  assert.equal(decision.target.name, "stone");
  assert.equal(decision.tool, pickaxe);
});

test("does not select the block directly supporting the player", () => {
  const support = makeBlock("dirt", 10, 63, -6);
  const nearby = makeBlock("oak_log", 11, 63, -6);
  const { bot } = makeBot([support, nearby]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);

  assert.equal(isSafeCommonBlock(bot, support, catalog), false);
  assert.equal(isSafeCommonBlock(bot, nearby, catalog), true);
});

test("policy must select a resource candidate before the block capability executes", async () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const { bot } = makeBot([log]);
  const autonomy = createBlockAutonomy(bot, { maxActions: 1 });

  const noSelection = await autonomy.runCycle("neural_policy");
  assert.equal(noSelection.reason, "neural_resource_target_required");
  assert.equal(bot.blockAt(log.position).name, "oak_log");

  const candidates = autonomy.candidates();
  const selected = candidates.find(candidate => candidate.block_name === "oak_log");
  assert.ok(selected);
  const decision = autonomy.decisionForCandidate(selected);
  assert.equal(decision.action, "break");
  assert.equal(decision.target.name, "oak_log");
  const result = await autonomy.runCycle("neural_policy", decision);
  assert.equal(result.success, true);
  assert.equal(result.block_name, "oak_log");
});

test("autonomous controller breaks and verifies one common resource block", async () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const { bot } = makeBot([log]);
  const events = [];
  const autonomy = createBlockAutonomy(bot, {
    maxActions: 1,
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });


  const candidate = autonomy.candidates().find(entry => entry.block_name === "oak_log");
  const decision = autonomy.decisionForCandidate(candidate);
  const result = await autonomy.runCycle("neural_policy", decision);

  assert.equal(result.success, true);
  assert.equal(result.action, "break");
  assert.equal(result.block_name, "oak_log");
  assert.equal(result.resulting_block, "air");
  assert.equal(autonomy.actionsCompleted, 1);
  assert.equal(
    events.some(event => event.name === "block_break_verified"),
    true
  );

  const limited = await autonomy.runCycle("limit_test");
  assert.equal(limited.reason, "action_limit_reached");
});

test("manual gather commands do not enable implicit background resource selection", async () => {
  const first = makeBlock("oak_log", 11, 63, -6);
  const second = makeBlock("oak_log", 12, 63, -6);
  const third = makeBlock("oak_log", 13, 63, -6);
  const { bot } = makeBot([first, second, third]);
  const autonomy = createBlockAutonomy(bot, { maxActions: 1 });

  const firstDecision = autonomy.chooseDecisionForBlockName("oak_log");
  const firstResult = await autonomy.runCycle("user_command", firstDecision);
  assert.equal(firstResult.success, true);

  const secondDecision = autonomy.chooseDecisionForBlockName("oak_log");
  const secondResult = await autonomy.runCycle("user_command", secondDecision);
  assert.equal(secondResult.success, true);
  assert.equal(autonomy.manualActionsCompleted, 2);
  assert.equal(autonomy.actionsCompleted, 0);

  const automaticResult = await autonomy.runCycle("background");
  assert.equal(automaticResult.reason, "neural_resource_target_required");
  assert.equal(autonomy.actionsCompleted, 0);

  autonomy.resetManualCommandBudget();
  assert.equal(autonomy.manualActionsCompleted, 0);
  assert.equal(autonomy.maxUserCommandActions, 64);
});

test("finds a safe marker placement beside the player, not inside its own feet column", () => {
  const support = makeBlock("stone", 11, 63, -6);
  const target = makeBlock("air", 11, 64, -6, { boundingBox: "empty" });
  const { bot } = makeBot([support, target]);

  const placement = findSafeMarkerPlacement(bot);

  assert.ok(placement);
  assert.equal(placement.support.name, "stone");
  assert.equal(placement.targetPosition.x, 11);
  assert.equal(placement.targetPosition.y, 64);
  assert.equal(placement.targetPosition.z, -6);
});

test("does not choose a marker position occupied by another entity", () => {
  const support = makeBlock("stone", 11, 63, -6);
  const target = makeBlock("air", 11, 64, -6, { boundingBox: "empty" });
  const { bot } = makeBot([support, target]);
  bot.entities.other = {
    position: new Vec3(11.5, 64.5, -5.5)
  };

  assert.equal(findSafeMarkerPlacement(bot), null);
});

test("places and verifies a route marker only after enough travel and surplus blocks", async () => {
  const support = makeBlock("stone", 41, 63, -6);
  const target = makeBlock("air", 41, 64, -6, { boundingBox: "empty" });
  const dirt = { name: "dirt", count: 8, type: 3, slot: 9 };
  const planks = { name: "oak_planks", count: 8, type: 4, slot: 10 };
  const { bot, world } = makeBot([support, target], [dirt, planks]);
  const events = [];
  const autonomy = createBlockAutonomy(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  bot.entity.position = new Vec3(40.5, 64, -5.5);
  const decision = autonomy.chooseDecision();
  assert.equal(decision.action, "place");
  assert.equal(decision.item.name, "dirt");

  const result = await autonomy.runCycle("neural_policy", decision);

  assert.equal(result.success, true);
  assert.equal(result.action, "place");
  assert.equal(result.item_name, "dirt");
  assert.equal(result.resulting_block, "dirt");
  assert.equal(world.get(positionKey(new Vec3(41, 64, -6))).name, "dirt");
  assert.equal(dirt.count, 7);
  assert.equal(
    events.some(event => event.name === "block_place_verified"),
    true
  );
});

test("refuses to place a marker before enough travel or without a surplus stack", () => {
  const dirt = { name: "dirt", count: 2, type: 3, slot: 9 };
  const { bot } = makeBot([], [dirt]);
  const autonomy = createBlockAutonomy(bot, { markerTravelDistance: 24 });

  assert.equal(autonomy.chooseDecision().action, "idle");
  assert.equal(findMarkerItem(bot, 4), null);
});


test("leaves dropped items for the neural policy instead of pathfinding to them", async () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const { bot } = makeBot([log]);
  const drop = {
    id: 42,
    name: "item",
    type: "object",
    position: new Vec3(13, 64, -6)
  };
  bot.entities[drop.id] = drop;
  let pathfinderCalls = 0;
  bot.pathfinder = {
    async goto() {
      pathfinderCalls += 1;
    }
  };

  const autonomy = createBlockAutonomy(bot, { maxActions: 1 });
  const candidate = autonomy.candidates().find(entry => entry.block_name === "oak_log");
  const decision = autonomy.decisionForCandidate(candidate);
  const result = await autonomy.runCycle("neural_policy", decision);

  assert.equal(result.success, true);
  assert.equal(result.block_name, "oak_log");
  assert.equal(bot.entities[drop.id], drop);
  assert.equal(pathfinderCalls, 0);
});

test("can select one specific safe block for a curiosity experiment", () => {
  const log = makeBlock("oak_log", 11, 63, -6);
  const { bot } = makeBot([log]);
  const autonomy = createBlockAutonomy(bot, {
    searchDistance: 6,
    minimumResourceCount: 8
  });

  const decision = autonomy.chooseDecisionForBlockName("oak_log");
  assert.equal(decision.action, "break");
  assert.equal(decision.intent, "curiosity_investigate");
  assert.equal(decision.target.name, "oak_log");
  assert.equal(autonomy.availability().available, true);

  const unsupported = autonomy.chooseDecisionForBlockName("chest");
  assert.equal(unsupported.action, "idle");
});

test("manual target validation can find safe gather targets beyond immediate digging reach", () => {
  const distant = makeBlock("oak_log", 30, 64, -6, { visible: false });
  const { bot } = makeBot([distant]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);
  const autonomy = createBlockAutonomy(bot, { searchDistance: 6 });

  const nearbyOnly = autonomy.chooseDecisionForBlockName("oak_log");
  assert.equal(nearbyOnly.action, "idle");

  const navigationTarget = autonomy.chooseDecisionForBlockName("oak_log", {
    maxDistance: 32,
    allowLongRange: true,
    ignoreReachability: true,
    ignoreVisibility: true,
    count: 128
  });
  assert.equal(navigationTarget.action, "break");
  assert.equal(navigationTarget.target.name, "oak_log");
});

test("long-range target validation still rejects protected and structural blocks", () => {
  const chest = makeBlock("chest", 30, 64, -6);
  const button = makeBlock("oak_button", 28, 64, -6);
  const { bot } = makeBot([chest, button]);
  const catalog = buildCommonBlockCatalog(bot.registry.blocksByName);
  const autonomy = createBlockAutonomy(bot, { searchDistance: 6 });

  assert.equal(autonomy.chooseDecisionForBlockName("oak_button", {
    maxDistance: 32,
    allowLongRange: true,
    ignoreReachability: true,
    ignoreVisibility: true
  }).action, "idle");
  assert.equal(autonomy.chooseDecisionForBlockName("chest", {
    maxDistance: 32,
    allowLongRange: true,
    ignoreReachability: true,
    ignoreVisibility: true
  }).action, "idle");
});

test("block-name lookup can require an exact resource position", () => {
  const near = makeBlock("oak_log", 12, 64, -6);
  const far = makeBlock("oak_log", 20, 64, -6, { visible: false });
  const { bot } = makeBot([near, far]);
  const autonomy = createBlockAutonomy(bot, { searchDistance: 32 });

  const nearest = autonomy.chooseDecisionForBlockName("oak_log");
  assert.equal(nearest.action, "break");
  assert.equal(nearest.target.position.x, near.position.x);

  const exactFar = autonomy.chooseDecisionForBlockName("oak_log", {
    maxDistance: 32,
    allowLongRange: true,
    ignoreReachability: true,
    ignoreVisibility: true,
    position: far.position
  });
  assert.equal(exactFar.action, "break");
  assert.equal(exactFar.target.position.x, far.position.x);
});
