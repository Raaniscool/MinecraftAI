"use strict";

const DEFAULT_MAX_DISTANCE = 4;
const SAFE_BREAK_TARGETS = new Set(["dirt", "grass_block", "pink_petals"]);
const AIR_BLOCK_NAMES = new Set(["air", "cave_air", "void_air"]);

function blockDistance(a, b) {
  const dx = Number(a.x) - Number(b.x);
  const dy = Number(a.y) - Number(b.y);
  const dz = Number(a.z) - Number(b.z);
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

function isPlayerSupportBlock(bot, block) {
  if (!bot || !bot.entity || !bot.entity.position || !block || !block.position) {
    return false;
  }

  const position = bot.entity.position;
  const supportY = Math.floor(Number(position.y)) - 1;

  return (
    Math.floor(Number(block.position.x)) === Math.floor(Number(position.x)) &&
    Math.floor(Number(block.position.z)) === Math.floor(Number(position.z)) &&
    Math.floor(Number(block.position.y)) === supportY
  );
}

function isSafeBreakTarget(bot, block) {
  if (!bot || !block || !block.position) return false;
  if (!SAFE_BREAK_TARGETS.has(block.name)) return false;
  if (block.diggable === false) return false;
  if (isPlayerSupportBlock(bot, block)) return false;

  if (typeof bot.canDigBlock === "function" && !bot.canDigBlock(block)) {
    return false;
  }

  if (typeof bot.canSeeBlock === "function" && !bot.canSeeBlock(block)) {
    return false;
  }

  return true;
}

function findNearestSafeBlock(bot, maxDistance = DEFAULT_MAX_DISTANCE) {
  if (!bot || !bot.entity || !bot.entity.position) {
    return null;
  }

  if (typeof bot.findBlocks !== "function" || typeof bot.blockAt !== "function") {
    return null;
  }

  const safeDistance = Number.isFinite(Number(maxDistance))
    ? Math.max(1, Math.min(6, Number(maxDistance)))
    : DEFAULT_MAX_DISTANCE;

  const positions = bot.findBlocks({
    matching: block => Boolean(block && SAFE_BREAK_TARGETS.has(block.name)),
    maxDistance: safeDistance,
    count: 24
  });

  if (!Array.isArray(positions)) return null;

  const candidates = positions
    .map(position => bot.blockAt(position))
    .filter(block => isSafeBreakTarget(bot, block))
    .sort((a, b) =>
      blockDistance(a.position, bot.entity.position) -
      blockDistance(b.position, bot.entity.position)
    );

  return candidates[0] || null;
}

function createBlockInteraction(bot, options = {}) {
  const recordEvent =
    typeof options.recordEvent === "function" ? options.recordEvent : () => {};
  let busy = false;
  let activeDigInterrupt = null;

  async function breakNearestSafeBlock({ maxDistance = DEFAULT_MAX_DISTANCE } = {}) {
    if (busy) {
      return { success: false, reason: "interaction_busy" };
    }

    if (!bot || !bot.entity || typeof bot.dig !== "function") {
      return { success: false, reason: "bot_not_ready" };
    }

    const target = findNearestSafeBlock(bot, maxDistance);
    if (!target) {
      recordEvent("block_break_skipped", { reason: "no_safe_target" });
      return { success: false, reason: "no_safe_target" };
    }

    const position = {
      x: Number(target.position.x),
      y: Number(target.position.y),
      z: Number(target.position.z)
    };
    const blockName = target.name;

    // Re-read the block immediately before acting so stale chunk data is not used.
    const currentBlock = bot.blockAt(target.position);
    if (
      !currentBlock ||
      currentBlock.name !== blockName ||
      !isSafeBreakTarget(bot, currentBlock)
    ) {
      recordEvent("block_break_skipped", {
        reason: "target_changed_before_dig",
        target: position,
        block_name: blockName
      });
      return { success: false, reason: "target_changed_before_dig" };
    }

    busy = true;
    activeDigInterrupt = null;
    recordEvent("block_break_started", {
      target: position,
      block_name: blockName
    });

    try {
      await bot.dig(currentBlock, true);
      const remainingBlock = bot.blockAt(target.position);
      const verified = Boolean(
        remainingBlock && AIR_BLOCK_NAMES.has(remainingBlock.name)
      );

      const result = {
        success: verified,
        reason: verified
          ? "block_removed"
          : activeDigInterrupt || "block_removal_not_verified",
        target: position,
        block_name: blockName,
        resulting_block: remainingBlock ? remainingBlock.name : null
      };

      const eventName = verified
        ? "block_break_verified"
        : activeDigInterrupt
          ? "block_break_interrupted"
          : "block_break_unverified";
      recordEvent(eventName, result);
      return result;
    } catch (error) {
      const result = {
        success: false,
        reason: "dig_failed",
        target: position,
        block_name: blockName,
        message: error && error.message ? error.message : String(error)
      };
      recordEvent("block_break_failed", result);
      return result;
    } finally {
      busy = false;
      activeDigInterrupt = null;
    }
  }

  function cancelCurrentDig(reason = "cancelled") {
    if (!busy || typeof bot.stopDigging !== "function") return false;
    activeDigInterrupt = String(reason);
    try {
      bot.stopDigging();
      recordEvent("block_break_cancel_requested", { reason: activeDigInterrupt });
      return true;
    } catch (error) {
      recordEvent("block_break_cancel_failed", {
        reason: activeDigInterrupt,
        message: error && error.message ? error.message : String(error)
      });
      return false;
    }
  }

  return {
    breakNearestSafeBlock,
    findNearestSafeBlock: maxDistance => findNearestSafeBlock(bot, maxDistance),
    cancelCurrentDig,
    isBusy: () => busy
  };
}

module.exports = {
  DEFAULT_MAX_DISTANCE,
  SAFE_BREAK_TARGETS,
  AIR_BLOCK_NAMES,
  isPlayerSupportBlock,
  isSafeBreakTarget,
  findNearestSafeBlock,
  createBlockInteraction
};
