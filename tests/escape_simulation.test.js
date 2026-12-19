"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { selectSafetyOverride } = require("../src/navigation_safety");

const DIRECTIONS = {
  forward: yaw => ({ x: -Math.sin(yaw), z: Math.cos(yaw) }),
  left: yaw => ({ x: Math.cos(yaw), z: Math.sin(yaw) }),
  right: yaw => ({ x: -Math.cos(yaw), z: -Math.sin(yaw) }),
  back: yaw => ({ x: Math.sin(yaw), z: -Math.cos(yaw) })
};
const USABLE = new Set(["clear", "step_up"]);

function makeObservation(yaw, away, paths, distance) {
  return {
    position: { x: 0, y: 64, z: 0 },
    orientation: { yaw, pitch: 0 },
    health: 20,
    combat: { active: false, phase: "idle" },
    navigation: {
      paths,
      hostile_count: 1,
      nearest_hostile: {
        name: "zombie",
        distance,
        position: {
          x: -away.x * distance,
          y: 64,
          z: -away.z * distance
        }
      }
    }
  };
}

function makeRandom(seed) {
  let state = seed >>> 0;
  return () => {
    state = (1664525 * state + 1013904223) >>> 0;
    return state / 0x100000000;
  };
}

test("escape routing never selects a traversable direction that moves toward a hostile", () => {
  const random = makeRandom(0x4d494e45);
  const statuses = ["clear", "step_up", "blocked", "drop", "unknown"];
  let evades = 0;
  let recoveryProbes = 0;

  for (let index = 0; index < 1000; index += 1) {
    const yaw = (random() * 2 - 1) * Math.PI;
    const angle = (random() * 2 - 1) * Math.PI;
    const away = { x: Math.cos(angle), z: Math.sin(angle) };
    const distance = 0.1 + random() * 3.1;
    const paths = {};

    for (const direction of Object.keys(DIRECTIONS)) {
      paths[direction] = { status: statuses[Math.floor(random() * statuses.length)] };
    }

    const observation = makeObservation(yaw, away, paths, distance);
    const override = selectSafetyOverride("idle", observation);
    assert.ok(override, `scenario ${index}: imminent threat must produce a response`);

    const usableAwayRoutes = Object.entries(DIRECTIONS).filter(([direction, vectorFor]) => {
      if (!USABLE.has(paths[direction].status)) return false;
      const vector = vectorFor(yaw);
      return vector.x * away.x + vector.z * away.z > 0.05;
    });

    if (override.kind === "evade") {
      evades += 1;
      assert.ok(USABLE.has(paths[override.direction].status),
        `scenario ${index}: selected route must be traversable`);
      const vector = DIRECTIONS[override.direction](yaw);
      const awayScore = vector.x * away.x + vector.z * away.z;
      assert.ok(awayScore > 0.05,
        `scenario ${index}: escape route points toward/alongside hostile (score ${awayScore})`);
    } else {
      assert.equal(override.kind, "recovery",
        `scenario ${index}: unexpected response kind ${override.kind}`);
      assert.equal(override.action_name, "jump");
      assert.equal(usableAwayRoutes.length, 0,
        `scenario ${index}: recovery used despite an available route away from threat`);
      recoveryProbes += 1;
    }
  }

  assert.equal(evades + recoveryProbes, 1000);
});

test("escape recovery is used when the only clear route is not actually away from the hostile", () => {
  const paths = {
    forward: { status: "clear" },
    left: { status: "blocked" },
    right: { status: "clear" },
    back: { status: "blocked" }
  };
  const observation = makeObservation(0, { x: 0, z: -1 }, paths, 2);
  const override = selectSafetyOverride("idle", observation);

  assert.equal(override.kind, "recovery");
  assert.equal(override.action_name, "jump");
  assert.equal(override.reason, "hostile_no_away_route_jump_probe");
});
