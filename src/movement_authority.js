"use strict";

const DEFAULT_PRIORITIES = Object.freeze({
  neural_policy: 40,
  pathfinder: 60
});

function createMovementAuthority(options = {}) {
  const recordEvent = typeof options.recordEvent === "function"
    ? options.recordEvent
    : () => {};
  const priorities = { ...DEFAULT_PRIORITIES, ...(options.priorities || {}) };
  let current = null;
  let sequence = 0;

  function acquire(owner, details = {}) {
    const name = String(owner || "").trim();
    if (!name) throw new TypeError("A movement controller owner is required.");
    if (!Object.prototype.hasOwnProperty.call(DEFAULT_PRIORITIES, name)) {
      recordEvent("movement_control_rejected", {
        requested_owner: name,
        reason: "controller_not_authorized",
        ...details
      });
      return null;
    }
    const priority = Number.isFinite(Number(priorities[name]))
      ? Number(priorities[name])
      : 0;

    if (current && current.owner !== name && priority <= current.priority) {
      recordEvent("movement_control_rejected", {
        requested_owner: name,
        requested_priority: priority,
        active_owner: current.owner,
        active_priority: current.priority,
        reason: "higher_priority_controller_active",
        ...details
      });
      return null;
    }

    const previous = current;
    const lease = Object.freeze({ owner: name, priority, token: ++sequence });
    current = lease;

    if (previous && previous.owner !== name) {
      recordEvent("movement_control_preempted", {
        previous_owner: previous.owner,
        previous_priority: previous.priority,
        new_owner: name,
        new_priority: priority,
        ...details
      });
    }
    recordEvent("movement_control_acquired", {
      owner: name,
      priority,
      token: lease.token,
      ...details
    });
    return lease;
  }

  function release(leaseOrOwner, reason = "released") {
    if (!current) return false;
    const matches = typeof leaseOrOwner === "string"
      ? current.owner === leaseOrOwner
      : Boolean(leaseOrOwner && leaseOrOwner.token === current.token);
    if (!matches) return false;
    const released = current;
    current = null;
    recordEvent("movement_control_released", {
      owner: released.owner,
      priority: released.priority,
      token: released.token,
      reason
    });
    return true;
  }

  function owns(owner) {
    return Boolean(current && current.owner === owner);
  }

  function snapshot() {
    return current ? { ...current } : null;
  }

  return { acquire, release, owns, snapshot };
}

module.exports = {
  DEFAULT_PRIORITIES,
  createMovementAuthority
};
