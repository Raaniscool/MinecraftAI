"use strict";

const { Vec3 } = require("vec3");

const MAX_PLACEMENT_CANDIDATES = 8;
const DEFAULT_SCAN_DISTANCE = 4.5;
const MAX_PLACE_DISTANCE = 4.5;
const MAX_SUPPORT_BLOCKS_TO_SCAN = 64;

const FACES = Object.freeze([
  { x: 1, y: 0, z: 0 },
  { x: -1, y: 0, z: 0 },
  { x: 0, y: 1, z: 0 },
  { x: 0, y: -1, z: 0 },
  { x: 0, y: 0, z: 1 },
  { x: 0, y: 0, z: -1 }
]);

const AIR_NAMES = new Set(["air", "cave_air", "void_air"]);
const DEFAULT_PLAYER_WIDTH = 0.6;
const DEFAULT_PLAYER_HEIGHT = 1.8;

function targetOverlapsPlayer(bot, targetPosition) {
  const player = bot && bot.entity;
  const position = player && player.position;
  if (!position || !targetPosition) return true;

  const playerX = Number(position.x);
  const playerY = Number(position.y);
  const playerZ = Number(position.z);
  const blockX = Number(targetPosition.x);
  const blockY = Number(targetPosition.y);
  const blockZ = Number(targetPosition.z);
  if (![playerX, playerY, playerZ, blockX, blockY, blockZ].every(Number.isFinite)) {
    return true;
  }

  const reportedWidth = Number(player.width);
  const reportedHeight = Number(player.height);
  const width = Number.isFinite(reportedWidth) && reportedWidth > 0
    ? reportedWidth
    : DEFAULT_PLAYER_WIDTH;
  const height = Number.isFinite(reportedHeight) && reportedHeight > 0
    ? reportedHeight
    : DEFAULT_PLAYER_HEIGHT;
  const halfWidth = width / 2;

  return (
    blockX < playerX + halfWidth &&
    blockX + 1 > playerX - halfWidth &&
    blockY < playerY + height &&
    blockY + 1 > playerY &&
    blockZ < playerZ + halfWidth &&
    blockZ + 1 > playerZ - halfWidth
  );
}

function isPlaceableBlockItem(bot, item) {
  if (!bot || !bot.registry || !bot.registry.blocksByName || !item) return false;
  const definition = bot.registry.blocksByName[item.name];
  return Boolean(
    definition &&
    Number.isInteger(definition.id)
  );
}

function findPlaceableInventoryCandidates(bot) {
  const slots = bot && bot.inventory && Array.isArray(bot.inventory.slots)
    ? bot.inventory.slots
    : [];
  const candidates = [];

  for (let slot = 9; slot <= 45; slot += 1) {
    const item = slots[slot];
    if (!item || !Number.isInteger(Number(item.count)) || Number(item.count) <= 0) continue;
    if (!isPlaceableBlockItem(bot, item)) continue;
    candidates.push({
      slot,
      item_name: item.name,
      item_type: Number.isInteger(item.type) ? item.type : null,
      count: Number(item.count)
    });
  }
  return candidates;
}

function findPlacementCandidates(bot, options = {}) {
  if (
    !bot ||
    !bot.entity ||
    !bot.entity.position ||
    typeof bot.findBlocks !== "function" ||
    typeof bot.blockAt !== "function"
  ) return [];

  const maxDistance = Number.isFinite(Number(options.maxDistance))
    ? Math.max(1, Math.min(6, Number(options.maxDistance)))
    : DEFAULT_SCAN_DISTANCE;
  const maxCount = Number.isInteger(options.maxCount)
    ? Math.max(1, Math.min(32, options.maxCount))
    : MAX_PLACEMENT_CANDIDATES;

  let supportPositions;
  try {
    supportPositions = bot.findBlocks({
      matching: block => Boolean(
        block &&
        block.boundingBox === "block" &&
        Number.isInteger(block.type)
      ),
      maxDistance,
      count: MAX_SUPPORT_BLOCKS_TO_SCAN
    });
  } catch {
    return [];
  }
  if (!Array.isArray(supportPositions)) return [];

  const origin = bot.entity.position;
  const candidates = [];
  const seenTargets = new Set();

  for (const rawPosition of supportPositions) {
    if (!rawPosition) continue;
    const supportPosition = new Vec3(
      Math.floor(Number(rawPosition.x)),
      Math.floor(Number(rawPosition.y)),
      Math.floor(Number(rawPosition.z))
    );
    if (![supportPosition.x, supportPosition.y, supportPosition.z].every(Number.isFinite)) continue;

    const support = bot.blockAt(supportPosition);
    if (!support || support.boundingBox !== "block" || !Number.isInteger(support.type)) continue;
    if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(support)) continue;

    for (const face of FACES) {
      const targetPosition = supportPosition.offset(face.x, face.y, face.z);
      const key = [targetPosition.x, targetPosition.y, targetPosition.z].join(",");
      if (seenTargets.has(key)) continue;

      const targetBlock = bot.blockAt(targetPosition);
      if (!targetBlock || !AIR_NAMES.has(targetBlock.name)) continue;
      if (targetOverlapsPlayer(bot, targetPosition)) continue;

      const center = targetPosition.offset(0.5, 0.5, 0.5);
      const distance = typeof center.distanceTo === "function"
        ? center.distanceTo(origin)
        : Infinity;
      if (!Number.isFinite(distance) || distance > maxDistance) continue;

      seenTargets.add(key);
      candidates.push({
        target_position: {
          x: targetPosition.x,
          y: targetPosition.y,
          z: targetPosition.z
        },
        support_position: {
          x: supportPosition.x,
          y: supportPosition.y,
          z: supportPosition.z
        },
        support_block_name: support.name,
        support_block_type: support.type,
        face_vector: { x: face.x, y: face.y, z: face.z },
        distance: Number(distance.toFixed(2))
      });
    }
  }

  return candidates
    .sort((a, b) =>
      a.distance - b.distance ||
      a.target_position.y - b.target_position.y ||
      a.target_position.x - b.target_position.x ||
      a.target_position.z - b.target_position.z
    )
    .slice(0, maxCount)
    .map((candidate, index) => ({ index, ...candidate }));
}

async function placeSelectedBlock(bot, inventorySlot, candidate) {
  if (!bot || !bot.entity || !bot.inventory || typeof bot.placeBlock !== "function") {
    return { success: false, reason: "block_placement_unavailable" };
  }
  if (!Number.isInteger(inventorySlot) || inventorySlot < 9 || inventorySlot > 45) {
    return { success: false, reason: "invalid_block_inventory_slot" };
  }
  if (
    !candidate ||
    !candidate.target_position ||
    !candidate.support_position ||
    !candidate.face_vector
  ) {
    return { success: false, reason: "invalid_placement_candidate" };
  }

  const sourceItem = bot.inventory.slots[inventorySlot];
  if (!sourceItem || !isPlaceableBlockItem(bot, sourceItem) || Number(sourceItem.count) <= 0) {
    return { success: false, reason: "selected_slot_has_no_placeable_block" };
  }

  const blockDefinition = bot.registry.blocksByName[sourceItem.name];
  const rawCoordinates = [
    Number(candidate.support_position.x),
    Number(candidate.support_position.y),
    Number(candidate.support_position.z),
    Number(candidate.target_position.x),
    Number(candidate.target_position.y),
    Number(candidate.target_position.z)
  ];
  if (
    !rawCoordinates.every(Number.isInteger) ||
    !candidate.face_vector ||
    ![candidate.face_vector.x, candidate.face_vector.y, candidate.face_vector.z]
      .every(value => Number.isFinite(Number(value)))
  ) {
    return { success: false, reason: "invalid_placement_geometry" };
  }
  const supportPosition = new Vec3(...rawCoordinates.slice(0, 3));
  const targetPosition = new Vec3(...rawCoordinates.slice(3, 6));
  if (targetOverlapsPlayer(bot, targetPosition)) {
    return { success: false, reason: "placement_target_occupied_by_player" };
  }
  const face = candidate.face_vector;
  const validFace = FACES.find(value =>
    Number(face.x) === value.x &&
    Number(face.y) === value.y &&
    Number(face.z) === value.z
  );
  if (
    !validFace ||
    targetPosition.x !== supportPosition.x + validFace.x ||
    targetPosition.y !== supportPosition.y + validFace.y ||
    targetPosition.z !== supportPosition.z + validFace.z
  ) {
    return { success: false, reason: "invalid_placement_geometry" };
  }
  const targetCenter = targetPosition.offset(0.5, 0.5, 0.5);
  const liveDistance = targetCenter.distanceTo(bot.entity.position);
  if (!Number.isFinite(liveDistance) || liveDistance > MAX_PLACE_DISTANCE) {
    return {
      success: false,
      reason: "placement_target_out_of_reach",
      distance: Number.isFinite(liveDistance) ? Number(liveDistance.toFixed(2)) : null
    };
  }

  const support = bot.blockAt(supportPosition);
  if (
    !support ||
    support.name !== candidate.support_block_name ||
    support.type !== candidate.support_block_type ||
    support.boundingBox !== "block"
  ) {
    return { success: false, reason: "placement_support_changed" };
  }
  const targetBefore = bot.blockAt(targetPosition);
  if (!targetBefore || !AIR_NAMES.has(targetBefore.name)) {
    return { success: false, reason: "placement_target_no_longer_empty" };
  }
  if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(support)) {
    return { success: false, reason: "placement_support_not_visible" };
  }

  try {
    await bot.equip(sourceItem, "hand");
    await bot.placeBlock(support, new Vec3(validFace.x, validFace.y, validFace.z));
    if (typeof bot.waitForTicks === "function") await bot.waitForTicks(2);

    const placed = bot.blockAt(targetPosition);
    const success = Boolean(placed && placed.type === blockDefinition.id);
    return {
      success,
      reason: success ? "block_placement_verified" : "block_placement_unverified",
      item_name: sourceItem.name,
      inventory_slot: inventorySlot,
      target_position: {
        x: targetPosition.x,
        y: targetPosition.y,
        z: targetPosition.z
      },
      placed_block_name: placed ? placed.name : null,
      placed_block_type: placed && Number.isInteger(placed.type) ? placed.type : null
    };
  } catch (error) {
    return {
      success: false,
      reason: "block_placement_failed",
      item_name: sourceItem.name,
      inventory_slot: inventorySlot,
      message: error && error.message ? error.message : String(error)
    };
  }
}

module.exports = {
  AIR_NAMES,
  DEFAULT_SCAN_DISTANCE,
  FACES,
  MAX_PLACEMENT_CANDIDATES,
  MAX_PLACE_DISTANCE,
  findPlaceableInventoryCandidates,
  findPlacementCandidates,
  isPlaceableBlockItem,
  placeSelectedBlock
};
