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
  bot.entity = {
    position: { x: 10, y: 64, z: -5 }
  };
  bot.registry = {
    blocksByName: {
      lava: { id: 10 },
      flowing_lava: { id: 11 },
      fire: { id: 12 },
      soul_fire: { id: 13 }
    }
  };
  bot.pathfinder = {
    goals: [],
    stopCount: 0,
    movements: null,
    setMovements(movements) {
      this.movements = movements;
    },
    setGoal(goal) {
      this.goals.push(goal);
      this.goal = goal;
    },
    stop() {
      this.stopCount += 1;
    }
  };
  return bot;
}

function makeNavigator(bot, events = []) {
  return createGoalNavigator(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    },
    hostileEntityNames: ["zombie", "skeleton"],
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });
}

test("starts with a nearby A* destination and conservative movement settings", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  assert.equal(navigator.start("test"), true);
  assert.equal(navigator.isControlling(), true);
  assert.deepEqual(navigator.target, {
    x: 34,
    z: -5,
    direction: "east"
  });

  const goal = bot.pathfinder.goal;
  assert.ok(goal instanceof FakeGoalNearXZ);
  assert.equal(goal.x, 34);
  assert.equal(goal.z, -5);
  assert.equal(goal.range, 2);

  const movements = bot.pathfinder.movements;
  assert.equal(movements.canDig, false);
  assert.equal(movements.allow1by1towers, false);
  assert.equal(movements.allowParkour, false);
  assert.equal(movements.allowSprinting, false);
  assert.equal(movements.canOpenDoors, false);
  assert.equal(movements.maxDropDown, 1);
  assert.deepEqual(movements.scafoldingBlocks, []);
  assert.deepEqual([...movements.entitiesToAvoid].sort(), ["skeleton", "zombie"]);
  assert.deepEqual([...movements.blocksToAvoid].sort((a, b) => a - b), [10, 11, 12, 13]);
  assert.equal(events[0].name, "navigation_goal_set");
});

test("assigns the next cardinal waypoint after pathfinder goal cleanup", async () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);

  navigator.start("test");
  bot.entity.position = { x: 34, y: 64, z: -5 };
  bot.emit("goal_reached");

  // The pathfinder clears the completed goal after emitting goal_reached.
  bot.pathfinder.goal = null;
  await new Promise(resolve => setImmediate(resolve));

  assert.deepEqual(navigator.target, {
    x: 34,
    z: 19,
    direction: "south"
  });
  assert.equal(bot.pathfinder.goals.length, 2);
  assert.equal(bot.pathfinder.goal.x, 34);
  assert.equal(bot.pathfinder.goal.z, 19);
});

test("records when a manual destination supersedes an active exploration route", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("spawn");
  const previousTarget = navigator.target;
  assert.ok(previousTarget);

  assert.equal(navigator.goTo({ x: 42, z: 18 }, "user_collect"), true);
  assert.equal(
    events.some(event =>
      event.name === "navigation_stopped" &&
      event.details.reason === "superseded_by_manual_goal"
    ),
    true
  );
  assert.deepEqual(navigator.target, {
    x: 42,
    z: 18,
    direction: "command"
  });
});

test("supports one-shot direct goals for user commands", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  assert.equal(navigator.goTo({ x: 42, z: 18 }, "user_collect"), true);
  assert.deepEqual(navigator.target, {
    x: 42,
    z: 18,
    direction: "command"
  });
  assert.equal(bot.pathfinder.goal.x, 42);
  assert.equal(bot.pathfinder.goal.z, 18);

  bot.entity.position = { x: 42, y: 64, z: 18 };
  bot.emit("goal_reached");
  bot.pathfinder.goal = null;
  await new Promise(resolve => setImmediate(resolve));

  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(events.some(event => event.name === "navigation_manual_goal_reached"), true);
});

test("retries the same waypoint direction after a stop before arrival", () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);

  navigator.start("test");
  assert.equal(navigator.target.direction, "east");

  navigator.stop("test_death");
  navigator.start("respawn");

  assert.equal(navigator.target.direction, "east");
  assert.equal(navigator.target.x, 34);
  assert.equal(navigator.target.z, -5);
});

test("keeps hostile suspension if a threat appears during waypoint handoff", async () => {
  const bot = makeBot();
  const navigator = makeNavigator(bot);

  navigator.start("test");
  bot.emit("goal_reached");
  assert.equal(navigator.suspendForThreat({ name: "zombie", distance: 4.5 }), true);

  // The pathfinder clears the old completed goal after emitting goal_reached.
  bot.pathfinder.goal = null;
  await new Promise(resolve => setImmediate(resolve));

  assert.equal(navigator.isSuspended(), true);
  assert.equal(navigator.isControlling(), false);
  assert.deepEqual(navigator.target, {
    x: 10,
    z: 19,
    direction: "south"
  });
  assert.equal(bot.pathfinder.goal, null);

  assert.equal(navigator.resumeAfterThreat(), true);
  assert.equal(bot.pathfinder.goal.z, 19);
});

test("pauses A* for a nearby hostile and resumes the same goal afterward", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("test");
  const originalGoal = bot.pathfinder.goal;

  assert.equal(
    navigator.suspendForThreat({ name: "zombie", distance: 4.2 }),
    true
  );
  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.isSuspended(), true);
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(bot.pathfinder.goals.includes(null), true);

  assert.equal(navigator.resumeAfterThreat(), true);
  assert.equal(navigator.isControlling(), true);
  assert.equal(navigator.isSuspended(), false);
  assert.equal(bot.pathfinder.goal, originalGoal);
  assert.equal(events.some(event => event.name === "navigation_suspended"), true);
  assert.equal(events.some(event => event.name === "navigation_resumed"), true);
});

test("stops goal control when A* reports no path", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("test");
  bot.emit("path_update", { status: "noPath", path: [] });

  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal !== null, true);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(events.some(event => event.name === "navigation_goal_failed"), true);
});

test("stops goal control when A* search times out", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("test");
  bot.emit("path_update", { status: "timeout", path: [] });

  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal !== null, true);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(
    events.some(
      event =>
        event.name === "navigation_goal_failed" &&
        event.details.reason === "timeout"
    ),
    true
  );
});

test("records path resets so automatic replanning can be audited", () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("test");
  bot.emit("path_reset", "block_updated");

  assert.equal(navigator.isControlling(), true);
  assert.equal(
    events.some(
      event =>
        event.name === "navigation_path_reset" &&
        event.details.reason === "block_updated"
    ),
    true
  );
});


test("uses an injected curiosity goal provider instead of the fixed cardinal sequence", () => {
  const bot = makeBot();
  const events = [];
  const navigator = createGoalNavigator(bot, {
    recordEvent(name, details) {
      events.push({ name, details });
    },
    hostileEntityNames: ["zombie"],
    goalProvider(origin) {
      return {
        x: origin.x - 20,
        z: origin.z + 20,
        direction: "southwest",
        curiosity_score: 1.42,
        region: "-1,0"
      };
    },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  assert.equal(navigator.start("curiosity_test"), true);
  assert.deepEqual(navigator.target, {
    x: -10,
    z: 15,
    direction: "southwest",
    curiosity_score: 1.42,
    region: "-1,0"
  });
  assert.equal(bot.pathfinder.goal.x, -10);
  assert.equal(bot.pathfinder.goal.z, 15);
  assert.equal(events[0].name, "navigation_goal_set");
});
