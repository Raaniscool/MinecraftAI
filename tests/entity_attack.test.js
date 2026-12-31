"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { Vec3 } = require("vec3");

const { createEntityAttack, isAttackableEntity } = require("../src/entity_attack");

function makeBot() {
  const player = {
    id: 5, name: "player", username: "another-player", type: "player",
    position: new Vec3(1, 64, 0)
  };
  const sheep = {
    id: 6, name: "sheep", type: "animal", position: new Vec3(1, 64, 1)
  };
  const zombie = {
    id: 3, name: "zombie", type: "hostile", position: new Vec3(2, 64, 0)
  };
  const enderman = {
    id: 7, name: "enderman", type: "hostile", position: new Vec3(1, 64, 0)
  };
  return {
    entity: { position: new Vec3(0, 64, 0) },
    entities: { 3: zombie, 5: player, 6: sheep, 7: enderman },
    heldItem: { name: "iron_pickaxe" },
    attacks: [],
    async attack(entity) {
      this.attacks.push({ target: entity.id, held: this.heldItem && this.heldItem.name });
    },
    async waitForTicks() {},
    canSeeEntity: () => true
  };
}

test("attack capability accepts non-player entities without a mob-danger classification", () => {
  assert.equal(isAttackableEntity({ id: 1, name: "sheep", type: "animal" }), true);
  assert.equal(isAttackableEntity({ id: 2, name: "zombie", type: "hostile" }), true);
  assert.equal(isAttackableEntity({ id: 3, name: "enderman", type: "hostile" }), true);
  assert.equal(isAttackableEntity({ id: 4, name: "allay", type: "mob" }), true);
  assert.equal(isAttackableEntity({ id: 5, name: "bat", type: "ambient" }), true);
  assert.equal(isAttackableEntity({ id: 6, name: "dolphin", type: "passive" }), true);
  assert.equal(isAttackableEntity({ id: 7, name: "cod", type: "mob" }), true);
  assert.equal(isAttackableEntity({ id: 8, name: "cod", type: "water_creature" }), true);
  assert.equal(isAttackableEntity({
    id: 4, name: "player", username: "someone", type: "player"
  }), false);
  assert.equal(isAttackableEntity({
    id: 8, name: "item", type: "other"
  }), false);
  assert.equal(isAttackableEntity({
    id: 9, name: "arrow", type: "object"
  }), false);
  assert.equal(isAttackableEntity({
    id: 10, name: "boat", type: "object"
  }), false);
  assert.equal(isAttackableEntity({
    id: 11, name: "armor_stand", type: "living"
  }), false);
  assert.equal(isAttackableEntity({
    id: 12, name: "arrow", type: "projectile"
  }), false);
});

test("refuses dropped items before invoking the attack API", async () => {
  const bot = makeBot();
  bot.entities[8] = {
    id: 8, name: "item", type: "other", position: new Vec3(0.5, 64, 0)
  };
  const attack = createEntityAttack(bot, { clock: () => 10000 });

  const result = await attack.attackTarget(8);
  assert.equal(result.success, false);
  assert.equal(result.reason, "target_not_attackable_entity");
  assert.deepEqual(bot.attacks, []);
});

test("executes only the entity ID selected by the policy and does not equip a weapon", async () => {
  const bot = makeBot();
  const events = [];
  const attack = createEntityAttack(bot, {
    clock: () => 10000,
    recordEvent(name, details) { events.push({ name, details }); }
  });

  const result = await attack.attackTarget(6);
  assert.equal(result.success, true);
  assert.equal(result.target_name, "sheep");
  assert.equal(result.held_item, "iron_pickaxe");
  assert.equal(result.damage_confirmed, false);
  assert.deepEqual(bot.attacks, [{ target: 6, held: "iron_pickaxe" }]);
  assert.equal(events.some(event => event.name === "entity_attack_issued"), true);
});

test("never attacks a player and revalidates range and visibility", async () => {
  const bot = makeBot();
  const attack = createEntityAttack(bot, { clock: () => 10000 });

  assert.equal((await attack.attackTarget(5)).reason, "target_not_attackable_entity");
  bot.canSeeEntity = entity => entity.id !== 3;
  assert.equal((await attack.attackTarget(3)).reason, "target_not_visible");
  bot.canSeeEntity = () => true;
  bot.entities[3].position = new Vec3(8, 64, 0);
  assert.equal((await attack.attackTarget(3)).reason, "target_too_far");
});

test("applies a small action-rate cooldown without choosing a target", async () => {
  const bot = makeBot();
  let now = 10000;
  const attack = createEntityAttack(bot, { clock: () => now, cooldownMs: 900 });

  assert.equal((await attack.attackTarget(3)).success, true);
  assert.equal((await attack.attackTarget(6)).reason, "attack_cooldown");
  now += 901;
  assert.equal((await attack.attackTarget(6)).success, true);
  assert.deepEqual(bot.attacks.map(item => item.target), [3, 6]);
});
