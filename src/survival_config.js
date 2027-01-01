"use strict";

function isSurvivalFallbackEnabled(environment = process.env) {
  if (!environment || typeof environment !== "object") return false;
  return String(environment.MINEBRAIN_SURVIVAL_FALLBACK || "")
    .trim()
    .toLowerCase() === "true";
}

module.exports = { isSurvivalFallbackEnabled };
