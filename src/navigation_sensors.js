"use strict";

const PROBE_DISTANCES = [1.25, 2.25];
const DAMAGE_HAZARDS = new Set([
  "fire",
  "soul_fire",
  "campfire",
  "soul_campfire",
  "magma_block",
  "cactus",
  "sweet_berry_bush",
  "powder_snow",
  "wither_rose"
]);

function blockKind(block) {
  if (!block) return "unknown";
  const name = String(block.name || "").toLowerCase();
  // "lava" is the existing policy feature for damaging terrain, not just
  // liquid lava. Keep all known contact-damage blocks out of the clear path.
  if (name.includes("lava") || DAMAGE_HAZARDS.has(name)) return "lava";
  if (block.boundingBox === "empty") return "passable";
  if (block.boundingBox === "block") return "solid";
  return "unknown";
}

function safeBlockAt(bot, position) {
  try {
    return bot.blockAt(position) || null;
  } catch {
    return null;
  }
}

function probeDirection(bot, position, vector) {
  let sawStepUp = false;
  for (const distance of PROBE_DISTANCES) {
    const sample = position.offset(vector.x * distance, 0, vector.z * distance);
    const body = blockKind(safeBlockAt(bot, sample));
    const head = blockKind(safeBlockAt(bot, sample.offset(0, 1, 0)));
    if (body === "lava" || head === "lava") return { status: "lava", distance };
    if (body === "unknown" || head === "unknown") return { status: "unknown", distance };
    if (body === "solid") {
      const overhead = blockKind(safeBlockAt(bot, sample.offset(0, 2, 0)));
      if (head === "passable" && overhead === "passable") {
        sawStepUp = true;
        continue;
      }
      return { status: overhead === "unknown" ? "unknown" : "blocked", distance };
    }
    if (head === "solid") return { status: "blocked", distance };
    const floorOne = blockKind(safeBlockAt(bot, sample.offset(0, -1, 0)));
    const floorTwo = blockKind(safeBlockAt(bot, sample.offset(0, -2, 0)));
    if (floorOne === "lava" || floorTwo === "lava") return { status: "lava", distance };
    if (floorOne === "solid" || floorTwo === "solid") continue;
    if (floorOne === "unknown" || floorTwo === "unknown") return { status: "unknown", distance };
    return { status: "drop", distance };
  }
  return { status: sawStepUp ? "step_up" : "clear", distance: null };
}

function scanNavigation(bot) {
  if (!bot || !bot.entity || !bot.entity.position) {
    return {
      paths: {
        forward: { status: "unknown" },
        left: { status: "unknown" },
        right: { status: "unknown" },
        back: { status: "unknown" }
      }
    };
  }
  const yaw = Number(bot.entity.yaw) || 0;
  // Mineflayer's entity yaw uses 0 for north (-Z), increasing toward west.
  // Keep these vectors aligned with the controls applied by the body adapter.
  const forward = { x: -Math.sin(yaw), z: -Math.cos(yaw) };
  const left = { x: -Math.cos(yaw), z: Math.sin(yaw) };
  const right = { x: Math.cos(yaw), z: -Math.sin(yaw) };
  const back = { x: Math.sin(yaw), z: Math.cos(yaw) };
  return {
    paths: {
      forward: probeDirection(bot, bot.entity.position, forward),
      left: probeDirection(bot, bot.entity.position, left),
      right: probeDirection(bot, bot.entity.position, right),
      back: probeDirection(bot, bot.entity.position, back)
    }
  };
}

module.exports = { scanNavigation };
