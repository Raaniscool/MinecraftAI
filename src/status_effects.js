"use strict";

function normalizeStatusEffect(effect, registry, fallbackId = null) {
  if (!effect || typeof effect !== "object") return null;

  const hasFallbackId = fallbackId !== null &&
    fallbackId !== undefined &&
    fallbackId !== "";
  const parsedFallback = hasFallbackId ? Number(fallbackId) : Number.NaN;
  const id = Number.isInteger(effect.id)
    ? effect.id
    : Number.isInteger(parsedFallback)
      ? parsedFallback
      : null;
  if (id === null || id < 0) return null;

  const effectsById = registry && (
    registry.effectsById || registry.effects
  );
  const definition = effectsById instanceof Map
    ? effectsById.get(id)
    : effectsById && effectsById[id];
  const registeredName = definition && typeof definition.name === "string"
    ? definition.name
    : null;
  const name = (registeredName || `effect_${id}`)
    .replace(/^minecraft:/, "")
    .toLowerCase();

  const amplifier = Number.isInteger(effect.amplifier) && effect.amplifier >= 0
    ? effect.amplifier
    : 0;
  const duration = Number.isFinite(effect.duration) && effect.duration >= 0
    ? Math.trunc(effect.duration)
    : null;

  return { id, name, amplifier, duration };
}

function readStatusEffects(entity, registry) {
  const source = entity && entity.effects;
  let entries = [];

  if (source instanceof Map) {
    entries = Array.from(source.entries());
  } else if (Array.isArray(source)) {
    entries = source.map(effect => [
      effect && effect.id,
      effect
    ]);
  } else if (source && typeof source === "object") {
    entries = Object.entries(source);
  }

  return entries
    .map(([key, effect]) => normalizeStatusEffect(effect, registry, key))
    .filter(Boolean)
    .sort((left, right) => left.id - right.id);
}

module.exports = { normalizeStatusEffect, readStatusEffects };
