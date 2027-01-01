"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { Vec3 } = require("vec3");

const { createCuriosity } = require("../src/curiosity");

function makeBot() {
  const blocks = [
    { name: "oak_log", position: new Vec3(2, 64, 1) },
    { name: "grass_block", position: new Vec3(3, 63, 1) }
  ];
  return {
    entity: { position: new Vec3(1.5, 64, 1.5) },
    entities: {
      10: { id: 10, name: "sheep", type: "mob", position: new Vec3(4, 64, 1) }
    },
    inventory: {
      items: () => [{ name: "oak_log", count: 2 }]
    },
    findBlocks({ matching, count }) {
      return blocks.filter(block => matching(block)).slice(0, count).map(block => block.position);
    },
    blockAt(position) {
      return blocks.find(block =>
        block.position.x === position.x &&
        block.position.y === position.y &&
        block.position.z === position.z
      ) || null;
    },
    canSeeBlock() {
      return true;
    }
  };
}

test("turns newly observed blocks, entities, and items into persistent questions", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-questions-"));
  const statePath = path.join(directory, "curiosity.json");
  try {
    const curiosity = createCuriosity(makeBot(), { statePath });
    const observation = curiosity.observe();

    assert.ok(observation.open_question_count >= 3);
    assert.ok(observation.questions.some(question =>
      question.kind === "block" && question.subject === "oak_log"
    ));
    assert.ok(observation.questions.some(question =>
      question.kind === "entity" && question.subject === "sheep"
    ));
    assert.ok(observation.questions.some(question =>
      question.kind === "item" && question.subject === "oak_log"
    ));

    const summary = curiosity.summary();
    assert.ok(summary.known_item_type_count >= 1);
    assert.ok(curiosity.chooseQuestion());
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("records evidence for an answered question and preserves its status after restart", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-questions-"));
  const statePath = path.join(directory, "curiosity.json");
  try {
    const first = createCuriosity(makeBot(), { statePath });
    first.observe();
    const question = first.chooseQuestion();
    assert.ok(question);

    const updated = first.recordQuestionResult(question.id, {
      success: true,
      answered: true,
      reason: "experiment_verified",
      evidence: { output: "oak_planks" }
    });
    assert.equal(updated.status, "answered");
    assert.equal(updated.attempts, 1);

    const restarted = createCuriosity(makeBot(), { statePath });
    const restored = restarted.summary().recent_questions.find(entry => entry.id === question.id);
    assert.equal(restored.status, "answered");
    assert.equal(restored.last_result.evidence.output, "oak_planks");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("keeps a successful exploration probe open until the hypothesis has evidence", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-questions-"));
  const statePath = path.join(directory, "curiosity.json");
  try {
    const curiosity = createCuriosity(makeBot(), { statePath });
    curiosity.observe();
    const question = curiosity.summary().recent_questions.find(entry =>
      entry.kind === "environment_pattern"
    );
    assert.ok(question);

    const first = curiosity.recordQuestionResult(question.id, {
      success: true,
      answered: false,
      terminal: false,
      reason: "exploration_probe_started",
      evidence: { route_started: true }
    });
    assert.equal(first.status, "open");
    assert.equal(first.last_result.success, true);
    assert.equal(first.last_result.answered, false);
    assert.equal(first.evidence.length, 1);

    const second = curiosity.recordQuestionResult(question.id, {
      success: true,
      answered: false,
      terminal: false,
      reason: "more_observations_needed",
      evidence: { second_probe: true }
    });
    assert.equal(second.status, "open");
    assert.equal(second.evidence.length, 2);

    const third = curiosity.recordQuestionResult(question.id, {
      success: true,
      answered: false,
      terminal: false,
      reason: "third_observation",
      evidence: { third_probe: true }
    });
    assert.equal(third.status, "evidence_ready");
    assert.equal(third.evidence.length, 3);
    assert.equal(third.last_result.answered, false);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("retries uncertain questions and eventually parks terminally untestable ones", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "minebrain-curiosity-questions-"));
  const statePath = path.join(directory, "curiosity.json");
  try {
    const curiosity = createCuriosity(makeBot(), { statePath });
    curiosity.observe();
    const question = curiosity.chooseQuestion();
    assert.ok(question);

    curiosity.recordQuestionResult(question.id, {
      success: false,
      terminal: true,
      reason: "no_safe_test_available"
    });
    assert.equal(curiosity.chooseQuestion().id === question.id, false);
    const second = curiosity.recordQuestionResult(question.id, {
      success: false,
      terminal: true,
      reason: "no_safe_test_available"
    });
    const third = curiosity.recordQuestionResult(question.id, {
      success: false,
      terminal: true,
      reason: "no_safe_test_available"
    });

    assert.equal(second.status, "open");
    assert.equal(third.status, "parked");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});
