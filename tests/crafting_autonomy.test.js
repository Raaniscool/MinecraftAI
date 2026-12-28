"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { createCraftingAutonomy, isSafeCraftOutput } = require("../src/crafting_autonomy");

function makeBot() {
  const items = [{ name: "oak_log", count: 1, type: 1, slot: 9 }];
  const plankRecipe = {
    requiresTable: false,
    result: { id: 2, count: 4 },
    ingredients: [{ id: 1, count: 1 }]
  };

  const bot = {
    entity: { position: { x: 0, y: 64, z: 0 } },
    registry: {
      itemsByName: {
        oak_log: { id: 1, name: "oak_log" },
        oak_planks: { id: 2, name: "oak_planks" },
        sticks: { id: 3, name: "sticks" },
        wooden_pickaxe: { id: 4, name: "wooden_pickaxe" },
        wooden_sword: { id: 5, name: "wooden_sword" }
      },
      blocksByName: {}
    },
    inventory: { items: () => items },
    findBlock() {
      return null;
    },
    recipesFor(id) {
      if (id === 2 && items.some(item => item.name === "oak_log" && item.count > 0)) {
        return [plankRecipe];
      }
      return [];
    },
    async craft(recipe) {
      assert.equal(recipe, plankRecipe);
      const log = items.find(item => item.name === "oak_log");
      log.count -= 1;
      items.push({ name: "oak_planks", count: 4, type: 2, slot: 10 });
    }
  };

  return bot;
}

test("policy selects an exact recipe candidate and missing targets do not trigger crafting", async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-crafting-policy-"));
  try {
    const bot = makeBot();
    const crafting = createCraftingAutonomy(bot, {
      statePath: path.join(directory, "crafting.json")
    });
    const candidates = crafting.candidates();
    assert.equal(candidates.length, 1);
    assert.equal(candidates[0].output, "oak_planks");

    const unavailable = await crafting.runCycle("neural_policy");
    assert.equal(unavailable.reason, "neural_recipe_target_required");
    assert.equal(bot.inventory.items().some(item => item.name === "oak_planks"), false);

    const selected = crafting.decisionForCandidate(candidates[0]);
    assert.equal(selected.action, "craft");
    assert.equal(selected.output, "oak_planks");
    const result = await crafting.runCycle("neural_policy", selected);
    assert.equal(result.success, true);
    assert.equal(result.output, "oak_planks");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("registry-backed crafting exposes recipes without a positive name whitelist", () => {
  assert.equal(isSafeCraftOutput("oak_planks"), true);
  assert.equal(isSafeCraftOutput("crafting_table"), true);
  assert.equal(isSafeCraftOutput("wooden_pickaxe"), true);
  assert.equal(isSafeCraftOutput("oak_stairs"), true);
  assert.equal(isSafeCraftOutput("barrel"), true);
  assert.equal(isSafeCraftOutput("unfamiliar_modded_recipe_output"), true);
  assert.equal(isSafeCraftOutput("wooden_sword"), false);
  assert.equal(isSafeCraftOutput("bow"), false);
  assert.equal(isSafeCraftOutput("shield"), false);
  assert.equal(isSafeCraftOutput("tnt"), false);
  assert.equal(isSafeCraftOutput("not a valid item name"), false);
  assert.equal(isSafeCraftOutput(""), false);
});

test("policy recipe windows rotate across the registry and revalidate exact older selections", () => {
  const itemsByName = {};
  const recipeById = new Map();
  for (let index = 0; index < 200; index += 1) {
    const name = "craft_output_" + String(index).padStart(3, "0");
    const id = index + 100;
    itemsByName[name] = { id, name };
    recipeById.set(id, {
      requiresTable: false,
      result: { id, count: 1 },
      ingredients: []
    });
  }
  const bot = {
    entity: { position: { x: 0, y: 64, z: 0 } },
    registry: { itemsByName, blocksByName: {} },
    inventory: { items: () => [] },
    findBlock() { return null; },
    recipesFor(id) {
      const recipe = recipeById.get(id);
      return recipe ? [recipe] : [];
    }
  };
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-crafting-window-"));
  try {
    const crafting = createCraftingAutonomy(bot, {
      statePath: path.join(directory, "crafting.json")
    });
    const firstWindow = crafting.candidates();
    assert.equal(firstWindow.length, 8);
    const selectedBeforeRotation = firstWindow[0];

    const secondWindow = crafting.candidates();
    assert.equal(secondWindow.length, 8);
    assert.ok(secondWindow.some(candidate => Number(candidate.output.slice(-3)) >= 100));
    assert.notDeepEqual(
      secondWindow.map(candidate => candidate.output),
      firstWindow.map(candidate => candidate.output)
    );

    // The exact previously shown recipe remains revalidatable even when its
    // registry item is no longer in the current bounded scan window.
    const decision = crafting.decisionForCandidate(selectedBeforeRotation);
    assert.equal(decision.action, "craft");
    assert.equal(decision.output, selectedBeforeRotation.output);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("discovers an available recipe, crafts it, and verifies the inventory change", async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-crafting-"));
  const events = [];
  const bot = makeBot();
  const crafting = createCraftingAutonomy(bot, {
    statePath: path.join(directory, "crafting.json"),
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const decision = crafting.chooseDecision();
  assert.equal(decision.action, "craft");
  assert.equal(decision.output, "oak_planks");

  const result = await crafting.runCycle("test", decision);
  assert.equal(result.success, true);
  assert.equal(result.output, "oak_planks");
  assert.equal(result.count_after, 4);
  assert.equal(crafting.summary().crafted_outputs.includes("oak_planks"), true);
  assert.equal(events.some(event => event.name === "crafting_verified"), true);

  fs.rmSync(directory, { recursive: true, force: true });
});


test("crafting action budget resets per process while recipe memory persists", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-crafting-budget-"));
  const statePath = path.join(directory, "crafting.json");
  fs.writeFileSync(statePath, JSON.stringify({
    version: 1,
    craftedOutputs: [],
    actionsCompleted: 12
  }));

  const crafting = createCraftingAutonomy(makeBot(), {
    statePath,
    maxActions: 1
  });

  const decision = crafting.chooseDecision();
  assert.equal(decision.action, "craft");
  assert.equal(crafting.actionsCompleted, 0);
  assert.equal(crafting.summary().actions_completed_total, 12);
  assert.equal(crafting.summary().actions_this_run, 0);

  fs.rmSync(directory, { recursive: true, force: true });
});


test("chooses a recipe that actually consumes the question's input item", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-crafting-input-"));
  try {
    const crafting = createCraftingAutonomy(makeBot(), {
      statePath: path.join(directory, "crafting.json")
    });
    const decision = crafting.chooseDecisionForInputItem("oak_log");
    assert.equal(decision.action, "craft");
    assert.equal(decision.output, "oak_planks");
    assert.equal(decision.reason, "curiosity_input_item_experiment");

    const unavailable = crafting.chooseDecisionForInputItem("sticks");
    assert.equal(unavailable.action, "idle");
    assert.equal(unavailable.reason, "input_item_unavailable");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});
