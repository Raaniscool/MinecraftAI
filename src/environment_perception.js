"use strict";

const BODY_SAMPLE_HEIGHTS = [0.1, 0.9, 1.62];
const NEARBY_HORIZONTAL_OFFSETS = [-1, 0, 1];

function fluidKind(block) {
  if (!block || typeof block !== "object") return null;
  const name = String(block.name || "").replace(/^minecraft:/, "").toLowerCase();
  if (name === "water" || name === "bubble_column") return "water";
  if (name === "lava") return "lava";

  // Waterlogged blocks can expose their fluid state through block properties.
  try {
    const properties = typeof block.getProperties === "function"
      ? block.getProperties()
      : (block.properties || block._properties);
    if (properties && properties.waterlogged === true) return "water";
  } catch {
    // An unavailable property accessor does not invalidate other samples.
  }
  return null;
}

function safeBlockAt(bot, position) {
  try {
    return bot && typeof bot.blockAt === "function"
      ? bot.blockAt(position) || null
      : null;
  } catch {
    return null;
  }
}

function readFluidEnvironment(bot) {
  const position = bot && bot.entity && bot.entity.position;
  if (!position || typeof position.offset !== "function") {
    return {
      is_in_water: null,
      is_underwater: null,
      nearby_water_fraction: 0,
      is_in_lava: null,
      eyes_in_lava: null,
      nearby_lava_fraction: 0,
      fluid_sample_coverage: 0
    };
  }

  const verticalSamples = BODY_SAMPLE_HEIGHTS.map(height =>
    fluidKind(safeBlockAt(bot, position.offset(0, height, 0)))
  );
  const engineInWater = typeof bot.entity.isInWater === "boolean"
    ? bot.entity.isInWater
    : null;
  const engineInLava = typeof bot.entity.isInLava === "boolean"
    ? bot.entity.isInLava
    : null;

  let knownSamples = 0;
  let waterSamples = 0;
  let lavaSamples = 0;
  for (const dx of NEARBY_HORIZONTAL_OFFSETS) {
    for (const dz of NEARBY_HORIZONTAL_OFFSETS) {
      for (const height of BODY_SAMPLE_HEIGHTS) {
        const block = safeBlockAt(bot, position.offset(dx, height, dz));
        if (!block) continue;
        knownSamples += 1;
        const kind = fluidKind(block);
        if (kind === "water") waterSamples += 1;
        if (kind === "lava") lavaSamples += 1;
      }
    }
  }

  const knownVertical = verticalSamples.filter(kind => kind !== null);
  const bodyHasWater = verticalSamples.some(kind => kind === "water");
  const bodyHasLava = verticalSamples.some(kind => kind === "lava");

  return {
    is_in_water: engineInWater === null ? bodyHasWater : engineInWater,
    is_underwater: verticalSamples[2] === "water",
    nearby_water_fraction: knownSamples > 0 ? waterSamples / knownSamples : 0,
    is_in_lava: engineInLava === null ? bodyHasLava : engineInLava,
    eyes_in_lava: verticalSamples[2] === "lava",
    nearby_lava_fraction: knownSamples > 0 ? lavaSamples / knownSamples : 0,
    fluid_sample_coverage: knownSamples / (
      NEARBY_HORIZONTAL_OFFSETS.length *
      NEARBY_HORIZONTAL_OFFSETS.length *
      BODY_SAMPLE_HEIGHTS.length
    ),
    fluid_vertical_sample_coverage: knownVertical.length / BODY_SAMPLE_HEIGHTS.length
  };
}

module.exports = { fluidKind, readFluidEnvironment };
