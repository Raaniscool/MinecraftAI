"use strict";

const DEFAULT_GATHER_COUNT = 8;
const MAX_GATHER_COUNT = 64;

const COMMAND_HELP = [
  "Commands you can type while MINEBRAIN is running:",
  "  explore                 let the neural policy choose how to explore",
  "  collect wood [amount]   gather nearby logs and wood",
  "  collect stone [amount]  gather stone when a pickaxe is available",
  "  collect dirt [amount]   gather safe terrain blocks",
  "  find food               search for and harvest ripe sweet-berry bushes",
  "  craft tools             run one safe recipe-planning cycle",
  "  eat                     eat available food when hungry",
  "  investigate             try the next saved curiosity question",
  "  stop                    pause movement and autonomous actions",
  "  resume                  return movement control to the neural policy",
  "  status                  show health, hunger, inventory, and current goal",
  "  help                    show this list"
].join("\n");

function parseUserInstruction(input) {
  if (typeof input !== "string" || !input.trim()) {
    return { ok: false, reason: "empty_instruction" };
  }

  const text = input.trim().toLowerCase().replace(/[.!?]+$/g, "").trim();

  if (/^(help|commands|\?)$/.test(text)) return { ok: true, type: "help" };
  if (/^(stop|halt|pause|cancel|freeze)$/.test(text)) return { ok: true, type: "stop" };
  if (/^(resume|continue|unpause|go)$/.test(text)) return { ok: true, type: "resume" };
  if (/^(status|how are you|report)$/.test(text)) return { ok: true, type: "status" };
  if (/\b(explore|exploring|wander|roam)\b/.test(text)) return { ok: true, type: "explore" };
  if (/\b(investigate|experiment|research)\b/.test(text)) return { ok: true, type: "investigate" };
  if (/\b(find|look for|search for|scavenge)\b.*\b(food|berries|sweet berries)\b/.test(text)) {
    return { ok: true, type: "find_food", targetCount: 4 };
  }
  if (/\b(eat|consume|feed yourself)\b/.test(text)) return { ok: true, type: "eat" };
  if (/\b(craft|make|create)\b/.test(text)) return { ok: true, type: "craft" };

  if (/\b(collect|gather|mine|chop)\b/.test(text)) {
    let category = null;
    if (/\b(wood|log|logs|tree|trees|planks)\b/.test(text)) category = "wood";
    else if (/\b(stone|cobble|cobblestone|rock|rocks)\b/.test(text)) category = "stone";
    else if (/\b(dirt|sand|gravel|clay|terrain)\b/.test(text)) category = "terrain";
    if (!category) return { ok: false, reason: "gather_category_not_recognized" };

    const countMatch = text.match(/\b(\d+)\b/);
    const requestedCount = countMatch
      ? Math.max(1, Math.min(MAX_GATHER_COUNT, Number(countMatch[1])))
      : DEFAULT_GATHER_COUNT;
    return { ok: true, type: "gather", category, requestedCount };
  }

  return { ok: false, reason: "instruction_not_supported" };
}

module.exports = {
  COMMAND_HELP,
  DEFAULT_GATHER_COUNT,
  MAX_GATHER_COUNT,
  parseUserInstruction
};
