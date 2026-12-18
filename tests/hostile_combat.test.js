"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { Vec3 } = require("vec3");

const {
  createHostileCombat,
  findNearestHostile
} = require("../src/hostile_combat");

function makeBot() {
  const sword = { name: "iron_sword", type: 267, count: 1, slot: 10 };
  const pickaxe = { name: "iron_pickaxe", type: 257, count: 1, slot: 11 };
  const zombie = {
    id: 3,
    name: "zombie",
    type: "mob",
    position: new Vec3(2, 64, 0)
  };
  const enderman = {
    id: 7,
    name: "enderman",
    type: "mob",
    position: new Vec3(1, 64, 0)
  };
  const spider = {
    id: 8,
    name: "spider",
    type: "mob",
    position: new Vec3(1, 64, 1)
  };
  const skeleton = {
    id: 4,
    name: "skeleton",
    type: "mob",
    position: new Vec3(3, 64, 0)
  };
  const player = {
    id: 5,
    name: "player",
    username: "another-player",
    type: "player",
    position: new Vec3(1, 64, 0)
  };
  const sheep = {
    id: 6,
    name: "sheep",
    type: "mob",
    position: new Vec3(1, 64, 1)
  };

  return {
    entity: { position: new Vec3(0, 64, 0) },
    entities: { 3: zombie, 4: skeleton, 5: player, 6: sheep, 7: enderman, 8: spider },
    inventory: { items: () => [sword, pickaxe] },
    heldItem: pickaxe,
    attacks: [],
    equips: [],
    async equip(item, destination) {
      this.equips.push({ name: item.name, destination });
      this.heldItem = item;
    },
    async unequip() {
      this.heldItem = null;
    },
    async attack(entity) {
      this.attacks.push({ target: entity.id, held: this.heldItem && this.heldItem.name });
    },
    async waitForTicks() {},
    canSeeEntity: () => true
  };
}

test("selects only a nearby recognized hostile mob, never a player or passive entity", () => {
  const bot = makeBot();
  const target = findNearestHostile(bot);
  assert.equal(target.entity_id, 3);
  assert.equal(target.name, "zombie");
  assert.equal(target.hostile, true);
});

test("attacks a revalidated hostile mob using only the policy-selected held item", async () => {
  const bot = makeBot();
  const events = [];
  const combat = createHostileCombat(bot, {
    clock: () => 10000,
    recordEvent(name, details) { events.push({ name, details }); }
  });

  const result = await combat.attackTarget(3);
  assert.equal(result.success, true);
  assert.equal(result.target_name, "zombie");
  assert.equal(result.held_item, "iron_pickaxe");
  assert.equal(result.damage_confirmed, false);
  assert.deepEqual(bot.attacks, [{ target: 3, held: "iron_pickaxe" }]);
  assert.equal(bot.heldItem.name, "iron_pickaxe");
  assert.equal(bot.equips.length, 0);
  assert.equal(events.some(event => event.name === "combat_item_equipped"), false);
  assert.equal(events.some(event => event.name === "hostile_attack_issued"), true);
});

test("refuses player, passive, conditionally neutral, invisible, and distant targets", async () => {
  const bot = makeBot();
  bot.canSeeEntity = entity => entity.id !== 3;
  const combat = createHostileCombat(bot, { clock: () => 10000 });

  assert.equal((await combat.attackTarget(5)).reason, "target_not_a_hostile_mob");
  assert.equal((await combat.attackTarget(6)).reason, "target_not_a_hostile_mob");
  assert.equal((await combat.attackTarget(7)).reason, "target_not_a_hostile_mob");
  assert.equal((await combat.attackTarget(8)).reason, "target_not_a_hostile_mob");
  assert.equal((await combat.attackTarget(3)).reason, "target_not_visible");
  assert.equal((await combat.attackTarget(4)).success, true);

  bot.entities[4].position = new Vec3(8, 64, 0);
  assert.equal((await combat.attackTarget(4)).reason, "target_too_far");
});

test("allows an enderman only after explicit aggression is detected", async () => {
  const bot = makeBot();
  const combat = createHostileCombat(bot, { clock: () => 10000 });

  assert.equal(combat.findNearestHostile()?.entity_id, 3);
  bot.entities[7].isAngry = true;
  assert.equal(combat.findNearestHostile()?.entity_id, 7);

  const result = await combat.attackTarget(7);
  assert.equal(result.success, true);
  assert.equal(result.target_name, "enderman");
  assert.deepEqual(bot.attacks, [{ target: 7, held: "iron_pickaxe" }]);
});

test("applies a cooldown so the policy cannot spam attack calls", async () => {
  const bot = makeBot();
  let now = 10000;
  const combat = createHostileCombat(bot, { clock: () => now, cooldownMs: 900 });

  assert.equal((await combat.attackTarget(3)).success, true);
  assert.equal((await combat.attackTarget(3)).reason, "attack_cooldown");
  now += 901;
  assert.equal((await combat.attackTarget(3)).success, true);
  assert.equal(bot.attacks.length, 2);
});
