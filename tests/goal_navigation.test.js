"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");

const { createGoalNavigator } = require("../src/goal_navigation");

class FakeMovements {
  constructor() {
    this.blocksToAvoid = new Set();
  }
}

class FakeGoalNearXZ {
  constructor(x, z, range) {
    this.x = x;
    this.z = z;
    this.range = range;
  }
}

function makeBot() {
  const bot = new EventEmitter();
  bot.entity = { position: { x: 10, y: 64, z: -5 } };
  bot.registry = {
    blocksByName: {
      lava: { id: 10 },
      flowing_lava: { id: 11 },
      fire: { id: 12 },
      soul_fire: { id: 13 },
      campfire: { id: 14 },
      soul_campfire: { id: 15 },
      magma_block: { id: 16 },
      cactus: { id: 17 },
      sweet_berry_bush: { id: 18 },
      powder_snow: { id: 19 },
      wither_rose: { id: 20 }
    }
  };
  bot.pathfinder = {
    goals: [],
    movements: null,
    setMovements(movements) { this.movements = movements; },
    setGoal(goal) {
      this.goals.push(goal);
      this.goal = goal;
    },
    stop() { this.stopCount = (this.stopCount || 0) + 1; }
  };
  return bot;
}

function makeNavigator(bot, events = [], options = {}) {
  return createGoalNavigator(bot, {
    ...options,
    recordEvent(name, details) { events.push({ name, details }); },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });
}

test("does not move or create a destination until an explicit target is supplied", () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);

  assert.equal(navigator.isControlling(), false);
  assert.equal(bot.pathfinder.goals.length, 0);
  assert.equal(typeof navigator.start, "undefined");
  assert.equal(typeof navigator.restart, "undefined");
  assert.equal(typeof navigator.suspendForThreat, "undefined");
  assert.equal(typeof navigator.resumeAfterThreat, "undefined");
});


test("prepares conservative movement settings for item pickup", () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);

  assert.equal(navigator.prepareMovementForItemPickup(), true);
  const movements = bot.pathfinder.movements;
  assert.equal(movements.canDig, false);
  assert.equal(movements.allow1by1towers, false);
  assert.equal(movements.allowParkour, false);
  assert.equal(movements.allowSprinting, false);
  assert.equal(movements.canOpenDoors, false);
  assert.equal(movements.allowFreeMotion, false);
  assert.equal(movements.maxDropDown, 1);
  assert.deepEqual(movements.scafoldingBlocks, []);
  assert.deepEqual(
    [...movements.blocksToAvoid].sort((a, b) => a - b),
    [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]
  );
});

test("executes only an explicitly supplied destination with conservative movement settings", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  assert.equal(navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination"), true);
  assert.equal(navigator.isControlling(), true);
  assert.deepEqual(navigator.target, {
    x: 42,
    z: 18,
    direction: "command"
  });

  const goal = bot.pathfinder.goal;
  assert.ok(goal instanceof FakeGoalNearXZ);
  assert.equal(goal.x, 42);
  assert.equal(goal.z, 18);
  assert.equal(goal.range, 2);

  const movements = bot.pathfinder.movements;
  assert.equal(movements.canDig, false);
  assert.equal(movements.allow1by1towers, false);
  assert.equal(movements.allowParkour, false);
  assert.equal(movements.allowSprinting, false);
  assert.equal(movements.canOpenDoors, false);
  assert.equal(movements.maxDropDown, 1);
  assert.deepEqual(movements.scafoldingBlocks, []);
  assert.equal(Object.hasOwn(movements, "entitiesToAvoid"), false);
  assert.deepEqual(
    [...movements.blocksToAvoid].sort((a, b) => a - b),
    [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]
  );
  assert.equal(events[0].name, "navigation_goal_set");
});

test("ends a one-shot route when its explicitly selected destination is reached", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  bot.entity.position = { x: 42, y: 64, z: 18 };
  const reachedGoal = bot.pathfinder.goal;
  // The pinned pathfinder emits goal_reached before nulling its internal goal.
  bot.emit("goal_reached", reachedGoal);
  bot.pathfinder.goal = null;

  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(bot.pathfinder.goals.length, 1);
  assert.equal(events.some(event =>
    event.name === "navigation_manual_goal_reached"
  ), true);
});

test("retries a failed explicit route with bounded recovery, then releases control", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  const target = navigator.target;

  bot.emit("path_update", { status: "noPath", path: [] });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(navigator.isControlling(), true);
  assert.deepEqual(navigator.target, target);
  assert.equal(bot.pathfinder.movements.allowParkour, false);

  bot.emit("path_update", { status: "noPath", path: [] });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(navigator.isControlling(), true);
  assert.equal(bot.pathfinder.movements.allowParkour, true);

  bot.emit("path_update", { status: "noPath", path: [] });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(events.some(event =>
    event.name === "navigation_goal_failed" &&
    event.details.reason === "no_path"
  ), true);
});

test("releases control after a bounded stuck route is exhausted", async () => {
  const bot = makeBot();
  const events = [];
  let now = 10000;
  const navigator = makeNavigator(bot, events, {
    clock: () => now,
    stuckTimeoutMs: 2000,
    maxStuckRecoveries: 1
  });

  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  now += 2000;
  assert.equal(navigator.checkProgress(now).recovered, true);
  await new Promise(resolve => setImmediate(resolve));
  now += 2000;
  const exhausted = navigator.checkProgress(now);

  assert.equal(exhausted.exhausted, true);
  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(events.some(event =>
    event.name === "navigation_goal_failed" &&
    event.details.reason === "stuck_timeout"
  ), true);
});

test("notifies movement ownership only while executing an explicit route", () => {
  const bot = makeBot();
  const changes = [];
  const navigator = createGoalNavigator(bot, {
    onControlChange(change) { changes.push(change); },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  assert.equal(changes.length, 0);
  navigator.goTo({ x: 42, z: 18 }, "explicit_destination");
  assert.equal(changes.at(-1).active, true);
  assert.equal(changes.at(-1).controller, "pathfinder");
  navigator.stop("test_finish");
  assert.equal(changes.at(-1).active, false);
});

test("stopping an inactive navigator does not clear another pathfinder goal", () => {
  const bot = makeBot();
  const externalGoal = { type: "item_pickup" };
  bot.pathfinder.goal = externalGoal;
  const navigator = makeNavigator(bot);

  navigator.stop("unrelated_cleanup");

  assert.equal(bot.pathfinder.goal, externalGoal);
  assert.equal(navigator.isControlling(), false);
});

test("stopping a navigator preserves a replacement pathfinder goal", () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);
  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  const replacementGoal = { type: "item_pickup" };
  bot.pathfinder.goal = replacementGoal;

  navigator.stop("superseded");

  assert.equal(bot.pathfinder.goal, replacementGoal);
  assert.equal(navigator.isControlling(), false);
});

test("navigator drops ownership cleanly when another task replaces its goal", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);
  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  bot.pathfinder.goal = { type: "new_navigation_task" };

  const progress = navigator.checkProgress();

  assert.equal(progress.checked, false);
  assert.equal(progress.reason, "navigation_goal_replaced");
  assert.equal(navigator.isControlling(), false);
  assert.equal(events.some(event =>
    event.name === "navigation_control_lost" &&
    event.details.reason === "pathfinder_goal_replaced"
  ), true);
});

test("ignores a goal_reached event for a different pathfinder goal", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);
  navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination");
  const externalGoal = { type: "replacement_goal" };
  bot.pathfinder.goal = externalGoal;

  bot.emit("goal_reached", externalGoal);

  assert.equal(navigator.isControlling(), true);
  assert.equal(bot.pathfinder.goal, externalGoal);
  assert.equal(events.some(event =>
    event.name === "navigation_manual_goal_reached"
  ), false);
});

test("navigation completion is not interrupted by telemetry or control callback failures", () => {
  const bot = makeBot();
  const navigator = createGoalNavigator(bot, {
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    },
    recordEvent() { throw new Error("simulated telemetry failure"); },
    onControlChange() { throw new Error("simulated ownership callback failure"); }
  });

  assert.equal(navigator.goTo({ x: 42, z: 18 }, "explicit_test_destination"), true);
  const reachedGoal = bot.pathfinder.goal;
  assert.ok(reachedGoal);

  assert.doesNotThrow(() => bot.emit("goal_reached", reachedGoal));
  bot.pathfinder.goal = null;
  assert.equal(navigator.isControlling(), false);
});
