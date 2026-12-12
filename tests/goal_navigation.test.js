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

test("retries A* no-path results and escalates to parkour before releasing control", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);

  navigator.start("test");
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

test("retries pathfinder timeouts before marking a destination unreachable", async () => {
  const bot = makeBot();
  const events = [];
  const navigator = makeNavigator(bot, events);
  navigator.start("test");

  for (let attempt = 1; attempt <= 3; attempt += 1) {
    bot.emit("path_update", { status: "timeout", path: [] });
    await new Promise(resolve => setImmediate(resolve));
    if (attempt < 3) {
      assert.equal(navigator.isControlling(), true);
      assert.ok(navigator.target);
    }
  }

  assert.equal(navigator.isControlling(), false);
  assert.equal(navigator.target, null);
  assert.equal(bot.pathfinder.goal, null);
  assert.equal(events.some(event =>
    event.name === "navigation_goal_failed" &&
    event.details.reason === "timeout"
  ), true);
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

test("detects stalled navigation, replans, and temporarily enables parkour recovery", async () => {
  const bot = makeBot();
  const events = [];
  let now = 10000;
  const navigator = createGoalNavigator(bot, {
    clock: () => now,
    stuckTimeoutMs: 5000,
    maxStuckRecoveries: 2,
    recordEvent(name, details) { events.push({ name, details }); },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  navigator.start("stuck_test");
  const originalGoal = bot.pathfinder.goal;
  now += 5000;
  const first = navigator.checkProgress(now);
  assert.equal(first.recovered, true);
  assert.equal(first.attempt, 1);
  assert.equal(navigator.isControlling(), true);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(bot.pathfinder.goal, originalGoal);
  assert.equal(bot.pathfinder.movements.allowParkour, false);

  now += 5000;
  const second = navigator.checkProgress(now);
  assert.equal(second.recovered, true);
  assert.equal(second.attempt, 2);
  assert.equal(bot.pathfinder.movements.allowParkour, true);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(bot.pathfinder.goal, originalGoal);

  bot.entity.position = { x: 11, y: 64, z: -5 };
  now += 100;
  const progress = navigator.checkProgress(now);
  assert.equal(progress.moved, true);
  assert.equal(bot.pathfinder.movements.allowParkour, false);
  assert.equal(events.some(event => event.name === "navigation_recovery_succeeded"), true);
});

test("releases pathfinder ownership after bounded stuck recovery is exhausted", async () => {
  const bot = makeBot();
  const events = [];
  const controlChanges = [];
  let now = 1000;
  const navigator = createGoalNavigator(bot, {
    clock: () => now,
    stuckTimeoutMs: 2000,
    maxStuckRecoveries: 2,
    onControlChange(change) { controlChanges.push(change); },
    recordEvent(name, details) { events.push({ name, details }); },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  navigator.start("stuck_exhaustion_test");
  now += 2000;
  assert.equal(navigator.checkProgress(now).attempt, 1);
  await new Promise(resolve => setImmediate(resolve));
  now += 2000;
  assert.equal(navigator.checkProgress(now).attempt, 2);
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
  assert.equal(controlChanges.some(change => !change.active && change.reason === "stuck_recovery_exhausted"), true);
});

test("notifies the movement authority when A* starts and suspends", () => {
  const bot = makeBot();
  const changes = [];
  const navigator = createGoalNavigator(bot, {
    onControlChange(change) { changes.push(change); },
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  navigator.start("authority_test");
  assert.equal(changes.at(-1).active, true);
  assert.equal(changes.at(-1).controller, "pathfinder");
  navigator.suspendForThreat({ name: "zombie", distance: 4 });
  assert.equal(changes.at(-1).active, false);
  navigator.resumeAfterThreat();
  assert.equal(changes.at(-1).active, true);
  navigator.stop("test_finish");
  assert.equal(changes.at(-1).active, false);
});

test("does not count vertical bobbing as progress toward an XZ navigation goal", async () => {
  const bot = makeBot();
  let now = 20000;
  const navigator = createGoalNavigator(bot, {
    clock: () => now,
    stuckTimeoutMs: 5000,
    pathfinderApi: {
      Movements: FakeMovements,
      goals: { GoalNearXZ: FakeGoalNearXZ }
    }
  });

  navigator.start("vertical_bobbing_test");
  bot.entity.position = { x: 10, y: 65, z: -5 };
  now += 5000;
  const result = navigator.checkProgress(now);
  assert.equal(result.recovered, true);
  assert.equal(result.attempt, 1);
  await new Promise(resolve => setImmediate(resolve));
});
