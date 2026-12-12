"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { parseUserInstruction } = require("../src/command_interface");

test("parses control and information commands", () => {
  assert.equal(parseUserInstruction("stop").type, "stop");
  assert.equal(parseUserInstruction("resume").type, "resume");
  assert.equal(parseUserInstruction("explore").type, "explore");
  assert.equal(parseUserInstruction("status").type, "status");
  assert.equal(parseUserInstruction("help").type, "help");
});

test("parses resource gathering categories and clamps requested amounts", () => {
  assert.deepEqual(parseUserInstruction("collect some wood"), {
    ok: true, type: "gather", category: "wood", requestedCount: 8
  });
  assert.deepEqual(parseUserInstruction("gather 12 stone"), {
    ok: true, type: "gather", category: "stone", requestedCount: 12
  });
  assert.equal(parseUserInstruction("mine 99 dirt").requestedCount, 64);
  assert.equal(parseUserInstruction("collect 120 stone").requestedCount, 64);
  assert.equal(parseUserInstruction("collect 0 dirt").requestedCount, 1);
});

test("parses crafting, eating, and investigation commands", () => {
  assert.equal(parseUserInstruction("craft tools").type, "craft");
  assert.equal(parseUserInstruction("eat something").type, "eat");
  assert.equal(parseUserInstruction("investigate that").type, "investigate");
  assert.deepEqual(parseUserInstruction("find food"), {
    ok: true, type: "find_food", targetCount: 4
  });
  assert.equal(parseUserInstruction("look for berries").type, "find_food");
});

test("rejects vague or empty instructions without inventing a goal", () => {
  assert.equal(parseUserInstruction("").ok, false);
  assert.equal(parseUserInstruction("do something cool").ok, false);
  assert.equal(parseUserInstruction("collect stuff").reason, "gather_category_not_recognized");
});
