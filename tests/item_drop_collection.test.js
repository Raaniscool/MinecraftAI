"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");
const { collectNearestItemDrop } = require("../src/block_autonomy");
const { createMovementAuthority } = require("../src/movement_authority");

function makePosition(x, y, z) {
  return {
    x, y, z,
    distanceTo(other) {
      return Math.hypot(x - other.x, y - other.y, z - other.z);
    }
  };
}

function makePickupHarness() {
  const events = [];
  const authority = createMovementAuthority({
    recordEvent(name, details) { events.push({ name, details }); }
  });
  const bot = new EventEmitter();
  const player = {
    id: 1,
    position: makePosition(0, 64, 0)
  };
  const drop = {
    id: 2,
    name: "item",
    objectType: "Item",
    position: makePosition(2, 64, 0)
  };
  const inventory = [];
  bot.entity = player;
  bot.entities = { 2: drop };
  bot.inventory = {
    items() { return inventory; }
  };
  bot.waitForTicks = async () => {};
  let setGoalCalls = 0;
  let movementPreparationCalls = 0;
  bot.pathfinder = {
    prepareMovementForPickup() {
      movementPreparationCalls += 1;
      return true;
    },
    goal: null,
    setGoal(goal) {
      if (!goal) {
        this.goal = null;
        return;
      }
      setGoalCalls += 1;
      assert.equal(movementPreparationCalls, 1);
      assert.equal(authority.owns("pathfinder"), true);
      this.goal = goal;
      bot.emit("goal_updated", goal, false);
      queueMicrotask(() => {
        if (this.goal !== goal) return;
        inventory.push({ name: "sweet_berries", count: 2 });
        delete bot.entities[drop.id];
        bot.emit("playerCollect", player, drop);
        bot.emit("goal_reached", goal);
        this.goal = null;
      });
    }
  };
  return {
    bot,
    drop,
    authority,
    events,
    get setGoalCalls() { return setGoalCalls; },
    get movementPreparationCalls() { return movementPreparationCalls; }
  };
}

test("item-drop pickup rejects a noPath result instead of treating it as arrival", async () => {
  const harness = makePickupHarness();
  harness.bot.pathfinder.setGoal = function setGoal(goal) {
    this.goal = goal;
    harness.bot.emit("goal_updated", goal, false);
    harness.bot.emit("path_update", {
      status: "noPath",
      path: [],
      visitedNodes: 1
    });
  };

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    { movementAuthority: harness.authority, initialWaitMs: 0 }
  );

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_navigation_failed");
  assert.equal(result.message, "No path to the item drop.");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("goal_reached"), 0);
  assert.equal(harness.bot.listenerCount("path_update"), 0);
  assert.equal(harness.bot.listenerCount("goal_updated"), 0);
  assert.equal(harness.bot.listenerCount("path_stop"), 0);
});

test("item-drop pickup waits through partial path updates until goal_reached", async () => {
  const harness = makePickupHarness();
  harness.bot.pathfinder.setGoal = function setGoal(goal) {
    this.goal = goal;
    harness.bot.emit("goal_updated", goal, false);
    queueMicrotask(() => {
      harness.bot.emit("path_update", {
        status: "partial",
        path: [],
        visitedNodes: 10
      });
      assert.equal(harness.bot.pathfinder.goal, goal);
      assert.equal(harness.authority.owns("pathfinder"), true);
      harness.bot.inventory.items().push({ name: "sweet_berries", count: 2 });
      delete harness.bot.entities[harness.drop.id];
      harness.bot.emit("playerCollect", harness.bot.entity, harness.drop);
      harness.bot.emit("goal_reached", goal);
      this.goal = null;
    });
  };

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    { movementAuthority: harness.authority, initialWaitMs: 0 }
  );

  assert.equal(result.success, true);
  assert.equal(result.reason, "pickup_verified");
  assert.equal(harness.authority.snapshot(), null);
});


test("item-drop pickup always releases its listener and movement lease when telemetry throws", async () => {
  const harness = makePickupHarness();

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    () => {
      throw new Error("simulated telemetry failure");
    },
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0
    }
  );

  assert.equal(result.success, true);
  assert.equal(result.reason, "pickup_verified");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
  assert.equal(harness.bot.listenerCount("goal_reached"), 0);
  assert.equal(harness.bot.listenerCount("path_update"), 0);
  assert.equal(harness.bot.listenerCount("goal_updated"), 0);
  assert.equal(harness.bot.listenerCount("path_stop"), 0);
});


test("item-drop pickup refuses to use Mineflayer's permissive default movement profile", async () => {
  const harness = makePickupHarness();
  delete harness.bot.pathfinder.prepareMovementForPickup;

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    { movementAuthority: harness.authority, initialWaitMs: 0 }
  );

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_movement_profile_unavailable");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.setGoalCalls, 0);
  assert.equal(harness.movementPreparationCalls, 0);
});

test("item-drop pickup acquires and releases the shared pathfinder lease", async () => {
  const harness = makePickupHarness();
  const origin = makePosition(0, 64, 0);

  const result = await collectNearestItemDrop(
    harness.bot,
    origin,
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0,
      maxDistance: 8
    }
  );

  assert.equal(result.success, true);
  assert.equal(result.reason, "pickup_verified");
  assert.deepEqual(result.inventory_delta, { sweet_berries: 2 });
  assert.equal(harness.setGoalCalls, 1);
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
  assert.ok(harness.events.some(event =>
    event.name === "movement_control_acquired" &&
    event.details.owner === "pathfinder"
  ));
  assert.ok(harness.events.some(event =>
    event.name === "movement_control_released" &&
    event.details.reason === "item_drop_pickup_finished"
  ));
});

test("item-drop pickup refuses to navigate without movement authority", async () => {
  const harness = makePickupHarness();
  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    { initialWaitMs: 0 }
  );

  assert.equal(result.success, false);
  assert.equal(result.reason, "movement_authority_unavailable");
  assert.equal(harness.setGoalCalls, 0);
  assert.equal(harness.authority.snapshot(), null);
});

test("item-drop pickup does not replace an active pathfinder goal", async () => {
  const harness = makePickupHarness();
  const existingGoal = { type: "manual_destination" };
  harness.bot.pathfinder.goal = existingGoal;

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0
    }
  );

  assert.equal(result.success, false);
  assert.equal(result.reason, "movement_controller_busy");
  assert.equal(harness.setGoalCalls, 0);
  assert.equal(harness.bot.pathfinder.goal, existingGoal);
  assert.equal(harness.authority.snapshot(), null);
});

test("item-drop pickup rechecks pathfinder ownership after its initial wait", async () => {
  const harness = makePickupHarness();
  const existingGoal = { type: "manual_destination" };
  const operation = collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 40,
      maxDistance: 8
    }
  );

  await new Promise(resolve => setTimeout(resolve, 5));
  harness.bot.pathfinder.goal = existingGoal;
  const result = await operation;

  assert.equal(result.success, false);
  assert.equal(result.reason, "movement_controller_busy");
  assert.equal(harness.setGoalCalls, 0);
  assert.equal(harness.bot.pathfinder.goal, existingGoal);
  assert.equal(harness.authority.snapshot(), null);
});

test("item-drop pickup remains cancellable during post-navigation verification", async () => {
  const harness = makePickupHarness();
  let waitingForVerification = false;
  let cancelled = false;
  harness.bot.waitForTicks = () => {
    waitingForVerification = true;
    return new Promise(() => {});
  };

  const operation = collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0,
      cancellationPollMs: 10,
      shouldCancel: () => cancelled,
      maxDistance: 8
    }
  );

  const deadline = Date.now() + 1000;
  while (!waitingForVerification && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 5));
  }
  assert.equal(waitingForVerification, true);
  cancelled = true;
  const result = await operation;

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_cancelled");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
  assert.ok(harness.events.some(event => event.name === "item_pickup_cancelled"));
});

test("item-drop pickup releases the lease and clears its goal after a path stop", async () => {
  const harness = makePickupHarness();
  harness.bot.pathfinder.setGoal = function setGoal(goal) {
    assert.equal(harness.authority.owns("pathfinder"), true);
    this.goal = goal;
    if (goal) {
      harness.bot.emit("goal_updated", goal, false);
      queueMicrotask(() => harness.bot.emit("path_stop"));
    }
  };

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0
    }
  );

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_navigation_failed");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
  assert.equal(harness.bot.listenerCount("goal_reached"), 0);
  assert.equal(harness.bot.listenerCount("path_update"), 0);
  assert.equal(harness.bot.listenerCount("goal_updated"), 0);
  assert.equal(harness.bot.listenerCount("path_stop"), 0);
});

test("item-drop pickup cancels pathfinding when a manual command is paused", async () => {
  const harness = makePickupHarness();
  let cancelled = false;
  harness.bot.pathfinder.setGoal = function setGoal(goal) {
    assert.equal(harness.authority.owns("pathfinder"), true);
    this.goal = goal;
    if (goal) harness.bot.emit("goal_updated", goal, false);
  };

  const operation = collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0,
      cancellationPollMs: 10,
      shouldCancel: () => cancelled,
      maxDistance: 8
    }
  );
  await new Promise(resolve => setTimeout(resolve, 25));
  cancelled = true;
  const result = await operation;

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_cancelled");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
  assert.equal(harness.bot.listenerCount("goal_reached"), 0);
  assert.equal(harness.bot.listenerCount("path_update"), 0);
  assert.equal(harness.bot.listenerCount("goal_updated"), 0);
  assert.equal(harness.bot.listenerCount("path_stop"), 0);
  assert.ok(harness.events.some(event => event.name === "item_pickup_cancelled"));
});

test("item-drop cleanup preserves a newer pathfinder goal and lease", async () => {
  const harness = makePickupHarness();
  const replacementGoal = { type: "new_navigation_task" };
  let replacementLease = null;
  harness.bot.waitForTicks = async () => {
    replacementLease = harness.authority.acquire("pathfinder", {
      reason: "new_navigation_task"
    });
    harness.bot.pathfinder.goal = replacementGoal;
  };

  const result = await collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0,
      maxDistance: 8
    }
  );

  assert.equal(result.success, true);
  assert.equal(harness.bot.pathfinder.goal, replacementGoal);
  assert.equal(harness.authority.snapshot().token, replacementLease.token);
  assert.ok(harness.events.some(event =>
    event.name === "item_pickup_goal_preserved" &&
    event.details.reason === "pickup_no_longer_owns_navigation"
  ));
});

test("item-drop pickup respects an existing movement lease even while pathfinder goal is null", async () => {
  for (const owner of ["pathfinder", "neural_policy"]) {
    const harness = makePickupHarness();
    const existingLease = harness.authority.acquire(owner, { reason: "active_controller" });

    const result = await collectNearestItemDrop(
      harness.bot,
      makePosition(0, 64, 0),
      (name, details) => harness.events.push({ name, details }),
      {
        movementAuthority: harness.authority,
        initialWaitMs: 0
      }
    );

    assert.equal(result.success, false, owner);
    assert.equal(result.reason, "movement_controller_busy", owner);
    assert.equal(harness.setGoalCalls, 0, owner);
    assert.equal(harness.authority.snapshot().token, existingLease.token, owner);
  }
});

test("item-drop pickup cancels when its owning manual command is replaced", async () => {
  const harness = makePickupHarness();
  const originalCommand = { type: "find_food" };
  let activeCommand = originalCommand;
  let waitingForVerification = false;
  harness.bot.waitForTicks = () => {
    waitingForVerification = true;
    return new Promise(() => {});
  };

  const operation = collectNearestItemDrop(
    harness.bot,
    makePosition(0, 64, 0),
    (name, details) => harness.events.push({ name, details }),
    {
      movementAuthority: harness.authority,
      initialWaitMs: 0,
      cancellationPollMs: 10,
      shouldCancel: () => activeCommand !== originalCommand,
      maxDistance: 8
    }
  );

  const deadline = Date.now() + 1000;
  while (!waitingForVerification && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 5));
  }
  assert.equal(waitingForVerification, true);
  activeCommand = { type: "eat" };
  const result = await operation;

  assert.equal(result.success, false);
  assert.equal(result.reason, "pickup_cancelled");
  assert.equal(harness.authority.snapshot(), null);
  assert.equal(harness.bot.pathfinder.goal, null);
  assert.equal(harness.bot.listenerCount("playerCollect"), 0);
});
