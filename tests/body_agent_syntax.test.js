"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const test = require("node:test");

test("body agent runtime passes Node syntax validation without executing", () => {
  const target = path.join(__dirname, "..", "src", "body_agent.js");
  const result = spawnSync(process.execPath, ["--check", target], {
    encoding: "utf8"
  });

  assert.equal(
    result.status,
    0,
    [
      "The body agent failed Node syntax validation.",
      result.stdout || "",
      result.stderr || ""
    ].join("\n")
  );
});
