"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  createBlockInteraction,
  findNearestSafeBlock,
  isPlayerSupportBlock
} = require("../src/block_interaction");

function key(position) {
  return [position.x, position.y, position.z].join(",");
}

function makeBot(blocks, options = {}) {
  const byPosition = new Map(blocks.map(block => [key(block.position), block]));
  const bot = {
    entity: { position: { x: 10.5, y: 64, z: -5.5 } },
    findBlocks({ matching }) {
      return [...byPosition.values()]
        .filter(matching)
        .map(block => block.position);
    },
    blockAt(position) {
      return byPosition.get(key(position)) || null;
    },
    canDigBlock(block) {
      return block.diggable !== false;
    },
    canSeeBlock(block) {
      return block.visible !== false;
    },
    async dig(block) {
      if (options.dig) return options.dig(block, byPosition);
      byPosition.set(key(block.position), {
        name: "air",
        position: block.position
      });
    }
  };

  if (typeof options.stopDigging === "function") {
    bot.stopDigging = options.stopDigging;
  }

  return { bot, byPosition };
}

function block(name, x, y, z, extra = {}) {
  return {
    name,
    position: { x, y, z },
    ...extra
  };
}

test("does not select the block directly supporting the player", () => {
  const support = block("dirt", 10, 63, -6);
  const nearby = block("grass_block", 11, 63, -6);
  const { bot } = makeBot([support, nearby]);

  assert.equal(isPlayerSupportBlock(bot, support), true);
  assert.equal(isPlayerSupportBlock(bot, nearby), false);
  assert.equal(findNearestSafeBlock(bot), nearby);
});

test("only considers visible, diggable dirt, grass, and leaf litter blocks", () => {
  const hidden = block("dirt", 11, 63, -6, { visible: false });
  const outOfReach = block("grass_block", 12, 63, -6, { diggable: false });
  const forbidden = block("oak_log", 11, 64, -6);
  const { bot } = makeBot([hidden, outOfReach, forbidden]);

  assert.equal(findNearestSafeBlock(bot), null);
});

test("breaks one safe target and verifies the position became air", async () => {
  const target = block("grass_block", 11, 63, -6);
  const { bot } = makeBot([target]);
  const events = [];
  const interaction = createBlockInteraction(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const result = await interaction.breakNearestSafeBlock();

  assert.equal(result.success, true);
  assert.equal(result.reason, "block_removed");
  assert.equal(result.block_name, "grass_block");
  assert.equal(result.resulting_block, "air");
  assert.deepEqual(
    events.map(event => event.name),
    ["block_break_started", "block_break_verified"]
  );
});


test("finds and breaks visible leaf litter", async () => {
  const target = block("leaf_litter", 11, 63, -6);
  const { bot } = makeBot([target]);
  const events = [];
  const interaction = createBlockInteraction(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const selected = interaction.findNearestSafeBlock(4);
  assert.equal(selected, target);

  const result = await interaction.breakNearestSafeBlock();

  assert.equal(result.success, true);
  assert.equal(result.reason, "block_removed");
  assert.equal(result.block_name, "leaf_litter");
  assert.equal(result.resulting_block, "air");
  assert.equal(
    events.some(event => event.name === "block_break_verified"),
    true
  );
});

test("does not claim success when the server state does not show air", async () => {
  const target = block("dirt", 11, 63, -6);
  const { bot } = makeBot([target], {
    async dig() {
      // Simulate a dig request that did not change the observed world.
    }
  });
  const interaction = createBlockInteraction(bot);

  const result = await interaction.breakNearestSafeBlock();

  assert.equal(result.success, false);
  assert.equal(result.reason, "block_removal_not_verified");
  assert.equal(result.resulting_block, "dirt");
});

test("reports a dig error without crashing the controller", async () => {
  const target = block("dirt", 11, 63, -6);
  const { bot } = makeBot([target], {
    async dig() {
      throw new Error("simulated dig failure");
    }
  });
  const interaction = createBlockInteraction(bot);

  const result = await interaction.breakNearestSafeBlock();

  assert.equal(result.success, false);
  assert.equal(result.reason, "dig_failed");
  assert.equal(result.message, "simulated dig failure");
  assert.equal(interaction.isBusy(), false);
});

test("rejects concurrent block interactions", async () => {
  const target = block("dirt", 11, 63, -6);
  let releaseDig;
  const { bot } = makeBot([target], {
    dig() {
      return new Promise(resolve => {
        releaseDig = () => {
          resolve();
        };
      });
    }
  });
  const interaction = createBlockInteraction(bot);

  const first = interaction.breakNearestSafeBlock();
  const second = await interaction.breakNearestSafeBlock();

  assert.equal(second.success, false);
  assert.equal(second.reason, "interaction_busy");

  releaseDig();
  const firstResult = await first;
  assert.equal(firstResult.success, false);
  assert.equal(firstResult.reason, "block_removal_not_verified");
});


test("cancels an active dig when a hostile approaches", async () => {
  const target = block("dirt", 11, 63, -6);
  let finishDig;
  const { bot } = makeBot([target], {
    dig() {
      return new Promise(resolve => {
        finishDig = resolve;
      });
    },
    stopDigging() {
      finishDig();
    }
  });
  const events = [];
  const interaction = createBlockInteraction(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const pending = interaction.breakNearestSafeBlock();
  assert.equal(interaction.isBusy(), true);
  assert.equal(interaction.cancelCurrentDig("hostile_nearby"), true);

  const result = await pending;
  assert.equal(result.success, false);
  assert.equal(result.reason, "hostile_nearby");
  assert.equal(interaction.isBusy(), false);
  assert.equal(
    events.some(event => event.name === "block_break_cancel_requested"),
    true
  );
  assert.equal(
    events.some(event => event.name === "block_break_interrupted"),
    true
  );
});
