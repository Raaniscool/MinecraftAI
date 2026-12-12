"use strict";

const DEFAULT_GOAL_DISTANCE = 24;
const DEFAULT_GOAL_RADIUS = 2;
const DEFAULT_SEARCH_RADIUS = 64;

const DIRECTIONS = [
  { name: "east", x: 1, z: 0 },
  { name: "south", x: 0, z: 1 },
  { name: "west", x: -1, z: 0 },
  { name: "north", x: 0, z: -1 }
];

function createGoalNavigator(bot, options = {}) {
  const api = options.pathfinderApi || require("mineflayer-pathfinder");
  const Movements = api.Movements;
  const GoalNearXZ = api.goals && api.goals.GoalNearXZ;

  if (typeof Movements !== "function" || typeof GoalNearXZ !== "function") {
    throw new Error("mineflayer-pathfinder is missing Movements or GoalNearXZ.");
  }

  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const hostileEntityNames = Array.from(options.hostileEntityNames || []);
  const goalProvider = typeof options.goalProvider === "function"
    ? options.goalProvider
    : null;
  const goalDistance = Number.isFinite(options.goalDistance)
    ? Math.max(8, Math.min(48, Math.floor(options.goalDistance)))
    : DEFAULT_GOAL_DISTANCE;
  const goalRadius = Number.isFinite(options.goalRadius)
    ? Math.max(1, Math.min(5, Math.floor(options.goalRadius)))
    : DEFAULT_GOAL_RADIUS;
  const searchRadius = Number.isFinite(options.searchRadius)
    ? Math.max(16, Math.min(96, Math.floor(options.searchRadius)))
    : DEFAULT_SEARCH_RADIUS;

  let movements = null;
  let activeGoal = null;
  let activeTarget = null;
  let enabled = false;
  let suspended = false;
  let listenersBound = false;
  let nextDirection = 0;
  let goalAdvancePending = false;
  let manualGoal = false;

  function targetDetails() {
    return activeTarget ? { ...activeTarget } : null;
  }

  function configureMovements() {
    movements = new Movements(bot);

    // The first planner should navigate without altering the world.
    movements.canDig = false;
    movements.allow1by1towers = false;
    movements.allowParkour = false;
    movements.allowSprinting = false;
    movements.canOpenDoors = false;
    movements.allowFreeMotion = false;
    movements.maxDropDown = 1;
    movements.scafoldingBlocks = [];
    movements.allowEntityDetection = true;
    movements.entityCost = 8;
    movements.liquidCost = 8;
    movements.dontCreateFlow = true;
    movements.entitiesToAvoid = new Set(hostileEntityNames);

    const blocksToAvoid = new Set(movements.blocksToAvoid || []);
    const blockNames = ["lava", "flowing_lava", "fire", "soul_fire"];
    for (const name of blockNames) {
      const block = bot.registry &&
        bot.registry.blocksByName &&
        bot.registry.blocksByName[name];
      if (block && Number.isInteger(block.id)) {
        blocksToAvoid.add(block.id);
      }
    }
    movements.blocksToAvoid = blocksToAvoid;

    bot.pathfinder.setMovements(movements);
    bot.pathfinder.thinkTimeout = 5000;
    bot.pathfinder.tickTimeout = 40;
    bot.pathfinder.searchRadius = searchRadius;
  }

  function assignNextGoal(origin, reason) {
    if (
      !origin ||
      !Number.isFinite(Number(origin.x)) ||
      !Number.isFinite(Number(origin.z))
    ) {
      enabled = false;
      activeGoal = null;
      activeTarget = null;
      recordEvent("navigation_stopped", {
        reason: "invalid_origin",
        trigger: reason
      });
      return false;
    }

    let selected = null;
    if (goalProvider) {
      try {
        selected = goalProvider(origin, { reason, goalDistance });
      } catch (error) {
        recordEvent("navigation_goal_provider_failed", {
          reason,
          message: error && error.message ? error.message : String(error)
        });
      }
    }

    const fallbackDirection = DIRECTIONS[nextDirection % DIRECTIONS.length];
    const direction = selected && typeof selected.direction === "string"
      ? selected.direction
      : fallbackDirection.name;
    const target = selected &&
      Number.isFinite(Number(selected.x)) &&
      Number.isFinite(Number(selected.z))
      ? {
          x: Math.round(Number(selected.x)),
          z: Math.round(Number(selected.z))
        }
      : {
          x: Math.round(Number(origin.x) + fallbackDirection.x * goalDistance),
          z: Math.round(Number(origin.z) + fallbackDirection.z * goalDistance)
        };

    activeGoal = new GoalNearXZ(target.x, target.z, goalRadius);
    goalAdvancePending = false;
    manualGoal = false;
    activeTarget = {
      ...target,
      direction,
      ...(selected && Number.isFinite(Number(selected.curiosity_score))
        ? { curiosity_score: Number(selected.curiosity_score) }
        : {}),
      ...(selected && typeof selected.region === "string"
        ? { region: selected.region }
        : {})
    };
    enabled = true;

    // Preserve a hostile suspension if it occurs during deferred waypoint handoff.
    if (!suspended) bot.pathfinder.setGoal(activeGoal);
    recordEvent("navigation_goal_set", {
      target: targetDetails(),
      range: goalRadius,
      reason
    });
    return true;
  }

  function bindEvents() {
    if (listenersBound) return;
    listenersBound = true;

    bot.on("goal_reached", () => {
      if (!enabled || suspended || !activeGoal || goalAdvancePending) return;

      const reachedTarget = targetDetails();
      goalAdvancePending = true;
      recordEvent("navigation_goal_reached", {
        target: reachedTarget
      });

      if (manualGoal) {
        setImmediate(() => {
          if (!manualGoal || !goalAdvancePending) return;
          manualGoal = false;
          stop("manual_goal_reached");
          recordEvent("navigation_manual_goal_reached", { target: reachedTarget });
        });
        return;
      }

      // The pathfinder clears its completed goal after emitting this event.
      // Defer the next setGoal call so that cleanup cannot erase the new target.
      setImmediate(() => {
        if (!enabled || !goalAdvancePending) return;
        goalAdvancePending = false;
        if (!goalProvider) nextDirection += 1;
        if (bot.entity && bot.entity.position) {
          assignNextGoal(bot.entity.position, "goal_reached");
        } else {
          stop("goal_reached_without_position");
        }
      });
    });

    bot.on("path_update", result => {
      if (!result || !result.status) return;

      recordEvent("navigation_path_update", {
        status: result.status,
        target: targetDetails(),
        path_nodes: Array.isArray(result.path) ? result.path.length : null
      });

      if (
        (result.status === "noPath" || result.status === "timeout") &&
        enabled &&
        !suspended &&
        bot.pathfinder.goal === activeGoal
      ) {
        const failedTarget = targetDetails();
        const failedGoal = activeGoal;
        enabled = false;
        suspended = false;
        goalAdvancePending = false;
        manualGoal = false;
        activeGoal = null;
        activeTarget = null;

        // path_update is emitted before the pathfinder assigns its result.path.
        // Defer setGoal(null) so a partial best-path cannot overwrite the stop.
        setImmediate(() => {
          if (bot.pathfinder.goal === failedGoal) {
            bot.pathfinder.setGoal(null);
          }
        });

        recordEvent("navigation_goal_failed", {
          reason: result.status === "noPath" ? "no_path" : "timeout",
          target: failedTarget
        });
      }
    });

    bot.on("path_reset", reason => {
      recordEvent("navigation_path_reset", {
        reason: String(reason || "unknown"),
        target: targetDetails()
      });
    });
  }

  function start(reason = "spawn") {
    if (
      !bot ||
      !bot.entity ||
      !bot.entity.position ||
      !bot.pathfinder ||
      typeof bot.pathfinder.setGoal !== "function"
    ) {
      throw new Error("The Mineflayer pathfinder is not ready to start.");
    }

    if (enabled) bot.pathfinder.setGoal(null);
    configureMovements();
    bindEvents();
    enabled = true;
    suspended = false;
    goalAdvancePending = false;
    return assignNextGoal(bot.entity.position, reason);
  }

  function goTo(position, reason = "manual_command") {
    if (
      !position ||
      !Number.isFinite(Number(position.x)) ||
      !Number.isFinite(Number(position.z)) ||
      !bot || !bot.entity || !bot.pathfinder ||
      typeof bot.pathfinder.setGoal !== "function"
    ) return false;

    if (enabled && activeGoal) {
      const replacedTarget = targetDetails();
      bot.pathfinder.setGoal(null);
      recordEvent("navigation_stopped", {
        reason: "superseded_by_manual_goal",
        target: replacedTarget
      });
    }
    configureMovements();
    bindEvents();
    enabled = true;
    suspended = false;
    goalAdvancePending = false;
    manualGoal = true;
    const target = {
      x: Math.round(Number(position.x)),
      z: Math.round(Number(position.z)),
      direction: "command"
    };
    activeGoal = new GoalNearXZ(target.x, target.z, goalRadius);
    activeTarget = target;
    bot.pathfinder.setGoal(activeGoal);
    recordEvent("navigation_goal_set", {
      target: targetDetails(),
      range: goalRadius,
      reason
    });
    return true;
  }

  function stop(reason = "stopped") {
    const hadGoal = Boolean(activeGoal);
    enabled = false;
    suspended = false;
    goalAdvancePending = false;
    manualGoal = false;
    activeGoal = null;
    activeTarget = null;

    if (bot && bot.pathfinder && typeof bot.pathfinder.setGoal === "function") {
      bot.pathfinder.setGoal(null);
    } else if (bot && bot.pathfinder && typeof bot.pathfinder.stop === "function") {
      bot.pathfinder.stop();
    }

    if (hadGoal) {
      recordEvent("navigation_stopped", { reason });
    }
  }

  function suspendForThreat(threat) {
    if (!enabled || !activeGoal || suspended) return false;

    suspended = true;
    // stop() waits for the next node; clearing the goal releases route controls now.
    bot.pathfinder.setGoal(null);
    recordEvent("navigation_suspended", {
      reason: "nearby_hostile",
      hostile_name: threat && threat.name ? threat.name : "unknown",
      hostile_distance:
        threat && Number.isFinite(Number(threat.distance))
          ? Number(Number(threat.distance).toFixed(2))
          : null,
      target: targetDetails()
    });
    return true;
  }

  function resumeAfterThreat() {
    if (!enabled || !activeGoal || !suspended) return false;

    suspended = false;
    bot.pathfinder.setGoal(activeGoal);
    recordEvent("navigation_resumed", {
      reason: "hostile_no_longer_nearby",
      target: targetDetails()
    });
    return true;
  }

  function isControlling() {
    return enabled && (Boolean(activeGoal) || goalAdvancePending) && !suspended;
  }

  function isSuspended() {
    return suspended;
  }

  return {
    start,
    restart: start,
    goTo,
    stop,
    suspendForThreat,
    resumeAfterThreat,
    isControlling,
    isSuspended,
    get target() {
      return targetDetails();
    }
  };
}

module.exports = {
  DEFAULT_GOAL_DISTANCE,
  DEFAULT_GOAL_RADIUS,
  DEFAULT_SEARCH_RADIUS,
  DIRECTIONS,
  createGoalNavigator
};
