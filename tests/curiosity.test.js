"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { Vec3 } = require("vec3");

const { createCuriosity, regionKey } = require("../src/curiosity");

function makeBot() {
  const blocks = [
    { name: "oak_log", position: new Vec3(2, 64, 1) },
    { name: "grass_block", position: new Vec3(3, 63, 1) },
    { name: "dandelion", position: new Vec3(4, 64, 2) }
  ];
  return {
    entity: { position: new Vec3(1.5, 64, 1.5) },
    entities: {
      10: { id: 10, name: "sheep", type: "mob", position: new Vec3(4, 64, 1) }
    },
    findBlocks({ matching, count }) {
      return blocks.filter(block => matching(block)).slice(0, count).map(block => block.position);
    },
    blockAt(position) {
      return blocks.find(block =>
        block.position.x === position.x &&
        block.position.y === position.y &&
        block.position.z === position.z
      ) || null;
    },
    canSeeBlock() {
      return true;
    }
  };
}

test("records first-seen nearby block and entity types as novelty", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-"));
  const events = [];
  const curiosity = createCuriosity(makeBot(), {
    statePath: path.join(directory, "curiosity.json"),
    recordEvent(name, details) {
      events.push({ name, details });
    }
  });

  const first = curiosity.observe();
  assert.equal(first.new_region, true);
  assert.deepEqual(first.new_block_types, ["dandelion", "grass_block", "oak_log"]);
  assert.deepEqual(first.new_entity_types, ["sheep"]);
  assert.ok(first.novelty_score > 0);
  assert.equal(events.some(event => event.name === "curiosity_discovery"), true);

  const second = curiosity.observe();
  assert.equal(second.new_region, false);
  assert.deepEqual(second.new_block_types, []);
  assert.deepEqual(second.new_entity_types, []);

  fs.rmSync(directory, { recursive: true, force: true });
});

test("persists discovered features and visited regions across restarts", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-"));
  const statePath = path.join(directory, "curiosity.json");
  const bot = makeBot();

  const first = createCuriosity(bot, { statePath });
  first.observe();

  const restarted = createCuriosity(bot, { statePath });
  const afterRestart = restarted.observe();

  assert.equal(afterRestart.new_region, false);
  assert.deepEqual(afterRestart.new_block_types, []);
  assert.deepEqual(afterRestart.new_entity_types, []);
  assert.equal(restarted.summary().known_block_type_count, 3);
  assert.equal(regionKey(bot.entity.position), afterRestart.region);

  fs.rmSync(directory, { recursive: true, force: true });
});

test("selects exploration goals from multiple underexplored directions", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-"));
  const curiosity = createCuriosity(makeBot(), {
    statePath: path.join(directory, "curiosity.json")
  });
  const origin = new Vec3(0, 64, 0);

  const first = curiosity.chooseGoal(origin);
  const second = curiosity.chooseGoal(origin);

  assert.ok(first);
  assert.ok(second);
  assert.notEqual(first.direction, second.direction);
  assert.ok(Math.abs(first.x) + Math.abs(first.z) > 0);

  fs.rmSync(directory, { recursive: true, force: true });
});
