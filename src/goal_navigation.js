"use strict";

const DEFAULT_GOAL_RADIUS = 2;
const DEFAULT_SEARCH_RADIUS = 64;
const DEFAULT_STUCK_TIMEOUT_MS = 5500;
const DEFAULT_MAX_STUCK_RECOVERIES = 2;
const MOVEMENT_PROGRESS_EPSILON = 0.18;

function createGoalNavigator(bot, options = {}) {
  const api = options.pathfinderApi || require("mineflayer-pathfinder");
  const Movements = api.Movements;
  const GoalNearXZ = api.goals && api.goals.GoalNearXZ;

  if (typeof Movements !== "function" || typeof GoalNearXZ !== "function") {
    throw new Error("mineflayer-pathfinder is missing Movements or GoalNearXZ.");
  }

  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  const emitEvent = (name, details) => {
    try {
      recordEvent(name, details);
    } catch (error) {
      // Reporting must not interrupt pathfinder lifecycle events or ownership.
      console.warn("[MINEBRAIN] Navigation telemetry failed:", error && error.message
        ? error.message
        : String(error));
    }
  };
  const goalRadius = Number.isFinite(options.goalRadius)
    ? Math.max(1, Math.min(5, Math.floor(options.goalRadius)))
    : DEFAULT_GOAL_RADIUS;
  const searchRadius = Number.isFinite(options.searchRadius)
    ? Math.max(16, Math.min(96, Math.floor(options.searchRadius)))
    : DEFAULT_SEARCH_RADIUS;
  const stuckTimeoutMs = Number.isFinite(Number(options.stuckTimeoutMs))
    ? Math.max(1500, Math.min(30000, Number(options.stuckTimeoutMs)))
    : DEFAULT_STUCK_TIMEOUT_MS;
  const maxStuckRecoveries = Number.isFinite(Number(options.maxStuckRecoveries))
    ? Math.max(0, Math.min(5, Math.floor(Number(options.maxStuckRecoveries))))
    : DEFAULT_MAX_STUCK_RECOVERIES;
  const clock = typeof options.clock === "function" ? options.clock : Date.now;
  const onControlChange = typeof options.onControlChange === "function"
    ? options.onControlChange
    : () => {};

  let movements = null;
  let activeGoal = null;
  let activeTarget = null;
  let enabled = false;
  let listenersBound = false;
  let recoveryMode = false;
  let stuckRecoveries = 0;
  let lastProgressPosition = null;
  let lastProgressAt = 0;

  function notifyControl(active, reason) {
    try {
      onControlChange({ active, controller: "pathfinder", reason });
    } catch (error) {
      emitEvent("navigation_control_notification_failed", {
        active,
        reason,
        message: error && error.message ? error.message : String(error)
      });
    }
  }

  function captureProgressBaseline(now = clock()) {
    const position = bot && bot.entity && bot.entity.position;
    if (!position) {
      lastProgressPosition = null;
      lastProgressAt = now;
      return;
    }
    lastProgressPosition = {
      x: Number(position.x),
      y: Number(position.y),
      z: Number(position.z)
    };
    lastProgressAt = now;
  }

  function targetDetails() {
    return activeTarget ? { ...activeTarget } : null;
  }

  function configureMovements() {
    movements = new Movements(bot);
    movements.canDig = false;
    movements.allow1by1towers = false;
    movements.allowParkour = recoveryMode;
    movements.allowSprinting = recoveryMode;
    movements.canOpenDoors = false;
    movements.allowFreeMotion = false;
    movements.maxDropDown = 1;
    movements.scafoldingBlocks = [];
    movements.allowEntityDetection = true;
    movements.entityCost = 8;
    movements.liquidCost = 8;
    movements.dontCreateFlow = true;

    const blocksToAvoid = new Set(movements.blocksToAvoid || []);
    for (const name of [
      "lava",
      "flowing_lava",
      "fire",
      "soul_fire",
      "campfire",
      "soul_campfire",
      "magma_block",
      "cactus",
      "sweet_berry_bush",
      "powder_snow",
      "wither_rose"
    ]) {
      const block = bot.registry && bot.registry.blocksByName &&
        bot.registry.blocksByName[name];
      if (block && Number.isInteger(block.id)) blocksToAvoid.add(block.id);
    }
    movements.blocksToAvoid = blocksToAvoid;

    bot.pathfinder.setMovements(movements);
    bot.pathfinder.thinkTimeout = 5000;
    bot.pathfinder.tickTimeout = 40;
    bot.pathfinder.searchRadius = searchRadius;
  }

  function prepareMovementForItemPickup() {
    if (!bot || !bot.pathfinder || typeof bot.pathfinder.setMovements !== "function") {
      return false;
    }
    // Item collection is a short destination task, not a reason to inherit
    // permissive Movements defaults such as digging, towers, parkour,
    // sprinting, and four-block drops.
    recoveryMode = false;
    configureMovements();
    return true;
  }

  function bindEvents() {
    if (listenersBound) return;
    listenersBound = true;

    bot.on("goal_reached", reachedGoal => {
      // mineflayer-pathfinder 2.4.5 emits this event before clearing its
      // internal goal. Handle it synchronously: deferring with setImmediate
      // observes goal === null and leaves our movement lease active forever.
      if (
        !enabled ||
        !activeGoal ||
        (reachedGoal && reachedGoal !== activeGoal) ||
        bot.pathfinder.goal !== activeGoal
      ) return;
      const reachedTarget = targetDetails();
      // The pathfinder clears this goal immediately after the synchronous
      // goal_reached listener returns. Avoid re-entering setGoal(null) here.
      stop("explicit_destination_reached", { goalAlreadyReached: true });
      emitEvent("navigation_manual_goal_reached", { target: reachedTarget });
    });

    bot.on("path_update", result => {
      if (!result || !result.status) return;
      emitEvent("navigation_path_update", {
        status: result.status,
        target: targetDetails(),
        path_nodes: Array.isArray(result.path) ? result.path.length : null
      });

      if (
        (result.status === "noPath" || result.status === "timeout") &&
        enabled &&
        bot.pathfinder.goal === activeGoal
      ) {
        if (stuckRecoveries < maxStuckRecoveries) {
          stuckRecoveries += 1;
          if (stuckRecoveries >= 2 && !recoveryMode) {
            recoveryMode = true;
            configureMovements();
          }
          captureProgressBaseline();
          const attempt = stuckRecoveries;
          const failedTarget = targetDetails();
          const failedGoal = activeGoal;
          bot.pathfinder.setGoal(null);
          setImmediate(() => {
            if (
              !enabled ||
              activeGoal !== failedGoal ||
              (bot.pathfinder.goal && bot.pathfinder.goal !== failedGoal)
            ) return;
            bot.pathfinder.setGoal(activeGoal);
            notifyControl(true, "path_update_recovery_" + attempt);
          });
          emitEvent("navigation_recovery_attempted", {
            attempt,
            mode: recoveryMode ? "parkour_replan" : "pathfinder_replan",
            trigger_status: result.status,
            target: failedTarget
          });
          return;
        }

        const failedTarget = targetDetails();
        const failedGoal = activeGoal;
        enabled = false;
        notifyControl(false, "path_failed");
        activeGoal = null;
        activeTarget = null;
        lastProgressPosition = null;
        setImmediate(() => {
          if (bot.pathfinder.goal === failedGoal) bot.pathfinder.setGoal(null);
        });
        emitEvent("navigation_goal_failed", {
          reason: result.status === "noPath" ? "no_path" : "timeout",
          target: failedTarget
        });
      }
    });

    bot.on("path_reset", reason => {
      emitEvent("navigation_path_reset", {
        reason: String(reason || "unknown"),
        target: targetDetails()
      });
    });
  }

  function goTo(position, reason = "explicit_destination") {
    if (
      !position ||
      !Number.isFinite(Number(position.x)) ||
      !Number.isFinite(Number(position.z)) ||
      !bot ||
      !bot.entity ||
      !bot.pathfinder ||
      typeof bot.pathfinder.setGoal !== "function"
    ) return false;

    if (enabled && activeGoal) stop("superseded_by_explicit_destination");
    configureMovements();
    bindEvents();
    enabled = true;
    recoveryMode = false;
    stuckRecoveries = 0;
    const target = {
      x: Math.round(Number(position.x)),
      z: Math.round(Number(position.z)),
      direction: "command"
    };
    activeGoal = new GoalNearXZ(target.x, target.z, goalRadius);
    activeTarget = target;
    captureProgressBaseline();
    notifyControl(true, reason);
    bot.pathfinder.setGoal(activeGoal);
    emitEvent("navigation_goal_set", {
      target: targetDetails(),
      range: goalRadius,
      reason
    });
    return true;
  }

  function stop(reason = "stopped", options = {}) {
    const goalToStop = activeGoal;
    const hadGoal = Boolean(goalToStop);
    enabled = false;
    lastProgressPosition = null;
    activeGoal = null;
    activeTarget = null;
    recoveryMode = false;
    stuckRecoveries = 0;
    notifyControl(false, reason);

    // Pathfinder is shared with short-lived tasks such as item pickup. Clear
    // only the exact goal created by this navigator, never a replacement goal.
    if (
      hadGoal &&
      options.goalAlreadyReached !== true &&
      bot &&
      bot.pathfinder &&
      typeof bot.pathfinder.setGoal === "function" &&
      bot.pathfinder.goal === goalToStop
    ) {
      bot.pathfinder.setGoal(null);
    } else if (
      hadGoal &&
      options.goalAlreadyReached !== true &&
      bot &&
      bot.pathfinder &&
      typeof bot.pathfinder.setGoal !== "function" &&
      typeof bot.pathfinder.stop === "function"
    ) {
      bot.pathfinder.stop();
    }
    if (hadGoal) emitEvent("navigation_stopped", { reason });
  }

  function checkProgress(now = clock()) {
    if (!enabled || !activeGoal || !bot || !bot.entity || !bot.entity.position) {
      return { checked: false, reason: "navigation_not_active" };
    }
    if (bot.pathfinder.goal !== activeGoal) {
      const replacedTarget = targetDetails();
      enabled = false;
      activeGoal = null;
      activeTarget = null;
      lastProgressPosition = null;
      recoveryMode = false;
      stuckRecoveries = 0;
      notifyControl(false, "navigation_goal_replaced");
      emitEvent("navigation_control_lost", {
        reason: "pathfinder_goal_replaced",
        target: replacedTarget
      });
      return { checked: false, reason: "navigation_goal_replaced" };
    }

    const position = bot.entity.position;
    const current = { x: Number(position.x), y: Number(position.y), z: Number(position.z) };
    if (![current.x, current.y, current.z].every(Number.isFinite)) {
      return { checked: false, reason: "position_unavailable" };
    }
    if (!lastProgressPosition) {
      lastProgressPosition = current;
      lastProgressAt = now;
      return { checked: true, moved: false, reason: "baseline_created" };
    }

    const distance = Math.hypot(
      current.x - lastProgressPosition.x,
      current.z - lastProgressPosition.z
    );
    if (distance >= MOVEMENT_PROGRESS_EPSILON) {
      const recovered = stuckRecoveries > 0;
      lastProgressPosition = current;
      lastProgressAt = now;
      stuckRecoveries = 0;
      if (recoveryMode) {
        recoveryMode = false;
        configureMovements();
        if (enabled && activeGoal) bot.pathfinder.setGoal(activeGoal);
      }
      if (recovered) {
        emitEvent("navigation_recovery_succeeded", {
          target: targetDetails(),
          distance_moved: Number(distance.toFixed(2))
        });
      }
      return { checked: true, moved: true, distance };
    }

    if (now - lastProgressAt < stuckTimeoutMs) {
      return { checked: true, moved: false, elapsed_ms: now - lastProgressAt };
    }

    const failedTarget = targetDetails();
    emitEvent("navigation_stuck_detected", {
      target: failedTarget,
      elapsed_ms: now - lastProgressAt,
      recovery_attempt: stuckRecoveries + 1,
      max_recoveries: maxStuckRecoveries,
      position: current
    });

    if (stuckRecoveries < maxStuckRecoveries) {
      stuckRecoveries += 1;
      if (stuckRecoveries >= 2 && !recoveryMode) {
        recoveryMode = true;
        configureMovements();
      }
      lastProgressPosition = current;
      lastProgressAt = now;
      const attempt = stuckRecoveries;
      const targetGoal = activeGoal;
      bot.pathfinder.setGoal(null);
      setImmediate(() => {
        if (
          !enabled ||
          activeGoal !== targetGoal ||
          (bot.pathfinder.goal && bot.pathfinder.goal !== targetGoal)
        ) return;
        bot.pathfinder.setGoal(activeGoal);
        notifyControl(true, "stuck_recovery_attempt_" + attempt);
      });
      emitEvent("navigation_recovery_attempted", {
        attempt,
        mode: recoveryMode ? "parkour_replan" : "replan",
        target: failedTarget
      });
      return { checked: true, moved: false, recovered: true, attempt };
    }

    const failedGoal = activeGoal;
    enabled = false;
    activeGoal = null;
    activeTarget = null;
    lastProgressPosition = null;
    if (bot.pathfinder.goal === failedGoal) bot.pathfinder.setGoal(null);
    notifyControl(false, "stuck_recovery_exhausted");
    emitEvent("navigation_goal_failed", {
      reason: "stuck_timeout",
      target: failedTarget,
      recovery_attempts: stuckRecoveries
    });
    return { checked: true, moved: false, recovered: false, exhausted: true, goal: failedGoal };
  }

  function isControlling() {
    return enabled && Boolean(activeGoal);
  }

  return {
    goTo,
    stop,
    prepareMovementForItemPickup,
    isControlling,
    checkProgress,
    get target() {
      return targetDetails();
    }
  };
}

module.exports = {
  DEFAULT_GOAL_RADIUS,
  DEFAULT_SEARCH_RADIUS,
  DEFAULT_STUCK_TIMEOUT_MS,
  DEFAULT_MAX_STUCK_RECOVERIES,
  MOVEMENT_PROGRESS_EPSILON,
  createGoalNavigator
};
