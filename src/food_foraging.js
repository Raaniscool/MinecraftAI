"use strict";

function getSweetBerryBushAge(block) {
  if (!block || block.name !== "sweet_berry_bush") return null;
  if (typeof block.getProperties !== "function") return null;

  try {
    const properties = block.getProperties();
    const rawAge = properties && properties.age;
    const age = typeof rawAge === "number" ? rawAge : Number(rawAge);
    return Number.isInteger(age) && age >= 0 && age <= 3 ? age : null;
  } catch {
    return null;
  }
}

function isRipeSweetBerryBush(block) {
  const age = getSweetBerryBushAge(block);
  return age !== null && age >= 2;
}

function findNearestRipeSweetBerryBush(bot, options = {}) {
  if (
    !bot || !bot.entity || !bot.entity.position ||
    !bot.registry || !bot.registry.blocksByName ||
    typeof bot.findBlocks !== "function" ||
    typeof bot.blockAt !== "function"
  ) return null;

  const registryEntry = bot.registry.blocksByName.sweet_berry_bush;
  if (!registryEntry || !Number.isInteger(registryEntry.id)) return null;

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(4.5, Math.min(64, Number(options.maxDistance)))
    : 32;
  const maxBlocks = Number.isFinite(Number(options.maxBlocks))
    ? Math.max(1, Math.min(128, Math.floor(Number(options.maxBlocks))))
    : 64;

  let positions = [];
  try {
    positions = bot.findBlocks({
      matching: registryEntry.id,
      maxDistance,
      count: maxBlocks
    });
  } catch {
    return null;
  }

  return (Array.isArray(positions) ? positions : [])
    .map(position => {
      const block = bot.blockAt(position);
      if (!isRipeSweetBerryBush(block)) return null;
      if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(block)) return null;
      if (!block.position || typeof block.position.distanceTo !== "function") return null;
      const age = getSweetBerryBushAge(block);
      const distance = block.position.distanceTo(bot.entity.position);
      if (!Number.isFinite(distance) || distance < 0 || distance > maxDistance) return null;
      return { block, distance, age };
    })
    .filter(Boolean)
    .sort((a, b) => a.distance - b.distance)[0] || null;
}

module.exports = {
  getSweetBerryBushAge,
  isRipeSweetBerryBush,
  findNearestRipeSweetBerryBush
};
