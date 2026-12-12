"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  isEntityAggressive,
  isHostileEntity,
  NAVIGATION_AVOID_ENTITY_NAMES,
  scanNavigation,
  selectSafetyOverride,
  shouldEmergencyRetreat,
  shouldEvadeThreat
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

test("pathfinder avoidance excludes conditionally neutral mob types", () => {
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("zombie"), true);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("enderman"), false);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("spider"), false);
  assert.equal(NAVIGATION_AVOID_ENTITY_NAMES.has("zombified_piglin"), false);
});

test("conditionally neutral mobs are not threats unless aggression is explicit", () => {
  const botEntity = { id: 1, username: "MINEBRAIN", type: "player" };
  for (const name of ["enderman", "spider", "zombified_piglin"]) {
    assert.equal(isHostileEntity({ name, type: "mob" }, botEntity), false);
  }

  const angryEnderman = { name: "enderman", type: "mob", isAngry: true };
  const targetedSpider = {
    name: "spider",
    type: "mob",
    target: botEntity
  };

  assert.equal(isEntityAggressive(angryEnderman, botEntity), true);
  assert.equal(isHostileEntity(angryEnderman, botEntity), true);
  assert.equal(isHostileEntity(targetedSpider, botEntity), true);
});

test("neutral metadata is not guessed from version-specific numeric indexes", () => {
  const enderman = { name: "enderman", type: "mob", metadata: [true, 1, 0] };
  assert.equal(isHostileEntity(enderman), false);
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
    distance: 3.0,
    position: { x: 0, y: 64, z: 3 }
  };

  const override = selectSafetyOverride("idle", state);
  assert.equal(override.kind, "evade");
  assert.equal(override.direction, "back");
  assert.equal(override.action_name, "forward");
  assert.equal(override.sprint, true);
  assert.equal(override.reason, "nearby_hostile");
});

test("does not flee from a close hostile once MINEBRAIN has chosen to engage", () => {
  const state = observation({ health: 20 });
  state.combat = { active: true, phase: "engaging" };
  state.navigation.hostile_count = 1;
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 2.8,
    position: { x: 0, y: 64, z: 2.8 }
  };

  assert.equal(shouldEvadeThreat(state, state.navigation.nearest_hostile), true);
  assert.equal(shouldEmergencyRetreat(state, state.navigation.nearest_hostile), false);
  assert.equal(selectSafetyOverride("forward", state), null);
});

test("critical health or a low-health hostile group can still interrupt combat", () => {
  const state = observation({ health: 7 });
  state.combat = { active: true, phase: "engaging" };
  state.navigation.hostile_count = 2;
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 4.2,
    position: { x: 0, y: 64, z: 4.2 }
  };

  assert.equal(shouldEmergencyRetreat(state, state.navigation.nearest_hostile), true);
  assert.equal(selectSafetyOverride("forward", state).kind, "evade");
});

test("does not panic at a distant single hostile when health is good", () => {
  const state = observation({ health: 20 });
  state.navigation.hostile_count = 1;
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 5,
    position: { x: 0, y: 64, z: 5 }
  };
  assert.equal(shouldEvadeThreat(state, state.navigation.nearest_hostile), false);
  assert.equal(selectSafetyOverride("forward", state), null);
});

test("evades when critically weak or surrounded by multiple hostiles", () => {
  const state = observation({ health: 6 });
  state.navigation.hostile_count = 1;
  const threat = {
    name: "zombie",
    distance: 5,
    position: { x: 0, y: 64, z: 5 }
  };
  assert.equal(shouldEvadeThreat(state, threat), true);

  state.health = 10;
  state.navigation.hostile_count = 2;
  assert.equal(shouldEvadeThreat(state, threat), true);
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

test("uses a bounded jump probe instead of idling when every escape direction is unsafe", () => {
  const state = observation();
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 2.5,
    position: { x: 0, y: 64, z: 2.5 }
  };
  for (const direction of ["forward", "left", "right", "back"]) {
    state.navigation.paths[direction] = { status: "drop" };
  }

  const override = selectSafetyOverride("forward", state);
  assert.equal(override.kind, "recovery");
  assert.equal(override.action_name, "jump");
  assert.equal(override.duration_ticks, 6);
  assert.equal(override.reason, "hostile_no_safe_route_jump_probe");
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

test("probes with a short jump instead of idling when movement paths are blocked", () => {
  const state = observation();
  for (const direction of ["forward", "left", "right", "back"]) {
    state.navigation.paths[direction] = { status: "blocked" };
  }

  const override = selectSafetyOverride("forward", state);
  assert.equal(override.kind, "recovery");
  assert.equal(override.action_name, "jump");
  assert.equal(override.duration_ticks, 6);
  assert.equal(override.reason, "no_safe_route_jump_probe_forward");
});

test("uses a jump probe when a hostile is directly on the observed position", () => {
  const state = observation();
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 0,
    position: { x: 0, y: 64, z: 0 }
  };

  const override = selectSafetyOverride("idle", state);
  assert.equal(override.action_name, "jump");
  assert.equal(override.reason, "hostile_contact_jump_probe");
});

test("reacts to nearby group pressure until the policy commits to combat", () => {
  const state = observation({ health: 20 });
  state.navigation.hostile_count = 2;
  state.navigation.nearest_hostile = {
    name: "zombie",
    distance: 4,
    position: { x: 0, y: 64, z: 4 }
  };

  const retreat = selectSafetyOverride("idle", state);
  assert.equal(retreat.kind, "evade");

  state.combat = { active: true, phase: "engaging" };
  assert.equal(selectSafetyOverride("forward", state), null);
});
