"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  isHostileEntity,
  scanNavigation,
  selectSafetyOverride
} = require("../src/navigation_safety");

function observation(overrides = {}) {
  return {
    position: { x: 0, y: 64, z: 0 },
    orientation: { yaw: 0, pitch: 0 },
    navigation: {
      paths: {
        forward: { status: "clear" },
        left: { status: "clear" },
        right: { status: "clear" },
        back: { status: "clear" }
      },
      hostile_count: 0,
      nearest_hostile: null
    },
    ...overrides
  };
}

test("recognizes common hostile mobs but not players or passive mobs", () => {
  assert.equal(isHostileEntity({ name: "zombie", type: "mob" }), true);
  assert.equal(isHostileEntity({ name: "creeper", type: "mob" }), true);
  assert.equal(isHostileEntity({ name: "cow", type: "mob" }), false);
  assert.equal(isHostileEntity({ name: "zombie", type: "player", username: "zombie" }), false);
});

test("reroutes forward movement away from a detected drop", () => {
  const state = observation();
  state.navigation.paths.forward = { status: "drop" };

  const override = selectSafetyOverride("forward", state);
  assert.equal(override.kind, "redirect");
  assert.equal(override.direction, "left");
  assert.equal(override.action_name, "forward");
  assert.equal(override.reason, "unsafe_path_forward");
});

test("turns a one-block step into a forward jump", () => {
  const state = observation();
  state.navigation.paths.forward = { status: "step_up" };

  const override = selectSafetyOverride("forward", state);
  assert.equal(override.action_name, "forward_jump");
  assert.equal(override.reason, "step_up_required");

  assert.equal(
    selectSafetyOverride("forward_jump", state),
    null,
    "an already selected forward jump can use a clear one-block step"
  );
});

test("evades a nearby hostile along the safest direction away from it", () => {
  const state = observation();
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 3.5,
    position: { x: 0, y: 64, z: 3 }
  };

  const override = selectSafetyOverride("idle", state);
  assert.equal(override.kind, "evade");
  assert.equal(override.direction, "back");
  assert.equal(override.action_name, "forward");
  assert.equal(override.sprint, true);
  assert.equal(override.reason, "nearby_hostile");
});

test("does not trigger mob evasion outside the threat radius", () => {
  const state = observation();
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 7,
    position: { x: 0, y: 64, z: 7 }
  };

  assert.equal(selectSafetyOverride("forward", state), null);
});

test("stops when every route is unsafe", () => {
  const state = observation();
  for (const direction of ["forward", "left", "right", "back"]) {
    state.navigation.paths[direction] = { status: "drop" };
  }

  const override = selectSafetyOverride("forward", state);
  assert.equal(override.kind, "stop");
  assert.equal(override.action_name, "idle");
});

test("scans supported paths and identifies a drop ahead", () => {
  const position = {
    x: 0,
    y: 64,
    z: 0,
    offset(dx, dy, dz) {
      return {
        x: this.x + dx,
        y: this.y + dy,
        z: this.z + dz,
        offset: this.offset
      };
    }
  };

  const bot = {
    entity: { position, yaw: 0 },
    blockAt(point) {
      const y = Math.floor(point.y);
      const z = Math.floor(point.z);
      if (y >= 64) return { name: "air", boundingBox: "empty" };
      if (z > 0 && y <= 63) return { name: "air", boundingBox: "empty" };
      return { name: "stone", boundingBox: "block" };
    }
  };

  const scan = scanNavigation(bot);
  assert.equal(scan.paths.forward.status, "drop");
  assert.equal(scan.paths.left.status, "clear");
  assert.equal(scan.paths.right.status, "clear");
  assert.equal(scan.paths.back.status, "clear");
});
