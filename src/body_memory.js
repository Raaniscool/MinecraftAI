"use strict";

const mineflayer = require("mineflayer");
const { createMemoryBridge } = require("./memory_bridge");

const memory = createMemoryBridge({
  host: "127.0.0.1",
  port: 8765,
  agentId: "minebrain-001"
});

let bot = null;
let observationNumber = 0;
let previousHealth = null;
let previousFood = null;
let previousNearbyEntityIds = new Set();
let observationTimer = null;

function recordEvent(eventType, details = {}) {
  const event = {
    ...details,
    event_type: eventType,
    timestamp: new Date().toISOString()
  };

  console.log("[MINEBRAIN EVENT]", eventType, details);
  memory.send("event", event);
}

function getObservation() {
  if (!bot || !bot.entity || !bot.entity.position) return null;

  const position = bot.entity.position;
  const blockBelow = bot.blockAt(position.offset(0, -1, 0));

  const nearbyEntities = Object.values(bot.entities)
    .filter(entity => {
      if (!entity || entity === bot.entity || !entity.position) return false;
      return entity.position.distanceTo(position) <= 8;
    })
    .map(entity => ({
      entity_id: entity.id,
      name: entity.name || "unknown",
      username: entity.username || null,
      type: entity.type || "unknown",
      position: {
        x: Number(entity.position.x.toFixed(2)),
        y: Number(entity.position.y.toFixed(2)),
        z: Number(entity.position.z.toFixed(2))
      },
      distance: Number(entity.position.distanceTo(position).toFixed(2))
    }));

  return {
    observation_id: ++observationNumber,
    timestamp: new Date().toISOString(),

    position: {
      x: Number(position.x.toFixed(2)),
      y: Number(position.y.toFixed(2)),
      z: Number(position.z.toFixed(2))
    },

    orientation: {
      yaw: Number(bot.entity.yaw.toFixed(3)),
      pitch: Number(bot.entity.pitch.toFixed(3))
    },

    health: Number.isFinite(bot.health) ? bot.health : null,
    hunger: Number.isFinite(bot.food) ? bot.food : null,

    environment: {
      block_below: blockBelow ? blockBelow.name : null,
      dimension: bot.game ? bot.game.dimension : null
    },

    nearby_entities: nearbyEntities
  };
}

function observe() {
  const observation = getObservation();
  if (!observation) return;

  console.log("\n[MINEBRAIN OBSERVATION]");
  console.log(JSON.stringify(observation, null, 2));

  const currentNearbyIds = new Set();

  for (const entity of observation.nearby_entities) {
    const entityKey = String(entity.entity_id);
    currentNearbyIds.add(entityKey);

    if (!previousNearbyEntityIds.has(entityKey)) {
      recordEvent("entity_entered_range", { entity });
    }
  }

  for (const entityId of previousNearbyEntityIds) {
    if (!currentNearbyIds.has(entityId)) {
      recordEvent("entity_left_range", { entity_id: entityId });
    }
  }

  previousNearbyEntityIds = currentNearbyIds;
  memory.send("observation", observation);
}

function startBody() {
  bot = mineflayer.createBot({
    host: "127.0.0.1",
    port: 25565,
    username: "MINEBRAIN",
    auth: "offline",
    version: "1.21.11"
  });

  bot.once("login", () => {
    console.log("[MINEBRAIN] Logged in.");
    recordEvent("logged_in");
  });

  bot.once("spawn", () => {
    console.log("[MINEBRAIN] Spawned. Sensors initialized.");

    previousHealth = Number.isFinite(bot.health) ? bot.health : null;
    previousFood = Number.isFinite(bot.food) ? bot.food : null;

    recordEvent("spawned", {
      position: {
        x: Number(bot.entity.position.x.toFixed(2)),
        y: Number(bot.entity.position.y.toFixed(2)),
        z: Number(bot.entity.position.z.toFixed(2))
      }
    });

    observe();
  });

  bot.on("health", () => {
    const currentHealth = bot.health;
    const currentFood = bot.food;

    if (
      previousHealth !== null &&
      Number.isFinite(currentHealth) &&
      currentHealth !== previousHealth
    ) {
      const eventType =
        currentHealth < previousHealth ? "health_decreased" : "health_changed";

      recordEvent(eventType, {
        previous: previousHealth,
        current: currentHealth
      });
    }

    if (
      previousFood !== null &&
      Number.isFinite(currentFood) &&
      currentFood !== previousFood
    ) {
      const eventType =
        currentFood < previousFood ? "hunger_decreased" : "hunger_changed";

      recordEvent(eventType, {
        previous: previousFood,
        current: currentFood
      });
    }

    previousHealth = Number.isFinite(currentHealth) ? currentHealth : previousHealth;
    previousFood = Number.isFinite(currentFood) ? currentFood : previousFood;
  });

  bot.on("death", () => {
    recordEvent("death");
  });

  bot.on("respawn", () => {
    recordEvent("respawn");
  });

  bot.on("kicked", reason => {
    recordEvent("kicked", { reason: String(reason) });
  });

  bot.on("error", error => {
    console.error("[MINEBRAIN ERROR]", error.message);
    recordEvent("adapter_error", { message: error.message });
  });

  bot.on("end", () => {
    console.log("[MINEBRAIN] Disconnected.");
    if (observationTimer) clearInterval(observationTimer);
    recordEvent("adapter_disconnected");
    memory.close();
  });

  observationTimer = setInterval(observe, 5000);

  process.once("SIGINT", () => {
    console.log("\n[MINEBRAIN] Shutdown requested.");
    recordEvent("shutdown_requested");

    if (bot && typeof bot.quit === "function") {
      bot.quit("MINEBRAIN local shutdown");
    } else if (bot && typeof bot.end === "function") {
      bot.end();
    } else {
      memory.close();
    }
  });
}

memory.connect()
  .then(() => {
    console.log("[MEMORY] Agent:", memory.agentId);
    console.log("[MEMORY] Run:", memory.runId);
    startBody();
  })
  .catch(error => {
    console.error("[MINEBRAIN] Startup failed:", error.message);
    process.exitCode = 1;
  });
