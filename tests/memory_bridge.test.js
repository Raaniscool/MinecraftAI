"use strict";

const assert = require("node:assert/strict");
const net = require("node:net");
const test = require("node:test");
const { createMemoryBridge } = require("../src/memory_bridge");

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.removeListener("error", reject);
      resolve(server.address().port);
    });
  });
}

async function waitFor(predicate, message, timeoutMs = 2500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  throw new Error(message);
}

test("reconnects with a new run ID and sequence after the Python brain closes", async () => {
  const sessions = [];
  let connectionCount = 0;
  const server = net.createServer(client => {
    connectionCount += 1;
    const session = { socket: client, messages: [] };
    sessions.push(session);
    client.setEncoding("utf8");
    let pending = "";
    client.on("data", chunk => {
      pending += chunk;
      let boundary;
      while ((boundary = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, boundary);
        pending = pending.slice(boundary + 1);
        if (!line) continue;
        const message = JSON.parse(line);
        session.messages.push(message);
        if (connectionCount === 1 && message.payload?.event_type === "run_started") {
          // Acknowledge startup, then simulate a brain restart.
          client.write(JSON.stringify({
            ok: true,
            sequence: message.sequence,
            record_id: 1
          }) + "\n");
          client.end();
        } else {
          client.write(JSON.stringify({
            ok: true,
            sequence: message.sequence,
            record_id: session.messages.length
          }) + "\n");
        }
      }
    });
  });

  const port = await listen(server);
  const bridge = createMemoryBridge({
    port,
    agentId: "memory-bridge-test",
    retryDelayMs: 60
  });

  try {
    await bridge.connect();
    const firstRunId = bridge.runId;
    await waitFor(
      () => sessions.length === 1 && sessions[0].messages.length === 1 && !bridge.connected,
      "The simulated first brain connection did not close."
    );

    assert.equal(bridge.send("observation", { observation_id: 1 }), false);
    assert.equal(bridge.send("event", { event_type: "event_during_disconnect" }), false);

    await waitFor(
      () => sessions.length >= 2 && sessions[1].messages.length >= 2 && bridge.connected,
      "The memory bridge did not reconnect."
    );

    const firstSession = sessions[0].messages;
    const secondSession = sessions[1].messages;
    assert.equal(firstSession[0].payload.event_type, "run_started");
    assert.equal(firstSession[0].sequence, 1);

    assert.equal(secondSession[0].payload.event_type, "run_started");
    assert.equal(secondSession[0].sequence, 1);
    assert.notEqual(secondSession[0].run_id, firstRunId);
    assert.equal(secondSession[0].run_id, bridge.runId);
    assert.equal(secondSession[1].payload.event_type, "memory_bridge_reconnected");
    assert.deepEqual(secondSession[1].payload.dropped_while_disconnected, {
      messages: 2,
      observations: 1,
      events: 1
    });

    bridge.send("observation", { observation_id: 2 });
    await waitFor(
      () => sessions[1].messages.length >= 3,
      "The memory bridge did not resume sending observations after reconnect."
    );
    assert.equal(sessions[1].messages[2].sequence, 3);
    assert.equal(sessions[1].messages[2].payload.observation_id, 2);
    assert.equal(sessions[1].messages[2].run_id, bridge.runId);
  } finally {
    bridge.close();
    for (const session of sessions) {
      if (!session.socket.destroyed) session.socket.destroy();
    }
    await new Promise(resolve => server.close(resolve));
  }
});

test("close cancels reconnects and drops later messages without opening another run", async () => {
  let connections = 0;
  const sockets = new Set();
  const server = net.createServer(socket => {
    connections += 1;
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
    socket.on("data", () => socket.end());
  });
  const port = await listen(server);
  const bridge = createMemoryBridge({ port, retryDelayMs: 60 });

  try {
    await bridge.connect();
    await waitFor(() => !bridge.connected, "The first connection did not close.");
    bridge.close();
    await new Promise(resolve => setTimeout(resolve, 180));
    assert.equal(connections, 1);
    assert.equal(bridge.send("event", { event_type: "after_close" }), false);
  } finally {
    bridge.close();
    for (const socket of sockets) {
      if (!socket.destroyed) socket.destroy();
    }
    await new Promise(resolve => server.close(resolve));
  }
});

test("reports a written record as unacknowledged when the brain closes before acknowledging it", async () => {
  const sessions = [];
  const server = net.createServer(client => {
    const session = { socket: client, messages: [] };
    sessions.push(session);
    const sessionIndex = sessions.length;
    client.setEncoding("utf8");
    let pending = "";
    client.on("data", chunk => {
      pending += chunk;
      let boundary;
      while ((boundary = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, boundary);
        pending = pending.slice(boundary + 1);
        if (!line) continue;
        const message = JSON.parse(line);
        session.messages.push(message);
        if (sessionIndex === 1 && message.payload?.event_type === "run_started") {
          client.write(JSON.stringify({
            ok: true,
            sequence: message.sequence,
            record_id: 1
          }) + "\n");
        } else if (sessionIndex === 1) {
          // The message reached the test server, but it deliberately never
          // sends the application-level acknowledgement before disconnecting.
          client.destroy();
        } else {
          client.write(JSON.stringify({
            ok: true,
            sequence: message.sequence,
            record_id: session.messages.length
          }) + "\n");
        }
      }
    });
  });

  const port = await listen(server);
  const bridge = createMemoryBridge({
    port,
    agentId: "memory-bridge-unacked-test",
    retryDelayMs: 60
  });

  try {
    await bridge.connect();
    await waitFor(
      () => sessions.length === 1 && sessions[0].messages.length >= 1 && bridge.connected,
      "The first connection did not acknowledge its startup event."
    );
    assert.equal(sessions[0].messages[0].payload.event_type, "run_started");

    assert.equal(
      bridge.send("observation", { observation_id: "unacknowledged" }),
      true
    );
    await waitFor(
      () => sessions.length >= 2 && sessions[1].messages.length >= 2 &&
        sessions[1].messages.some(message =>
          message.payload?.event_type === "memory_bridge_reconnected"
        ) && bridge.connected,
      "The bridge did not reconnect and report the unacknowledged observation."
    );

    const reconnect = sessions[1].messages.find(message =>
      message.payload?.event_type === "memory_bridge_reconnected"
    );
    assert.equal(reconnect.payload.dropped_while_disconnected, undefined);
    assert.deepEqual(reconnect.payload.unacknowledged_at_disconnect, {
      messages: 1,
      observations: 1,
      events: 0
    });
  } finally {
    bridge.close();
    for (const session of sessions) {
      if (!session.socket.destroyed) session.socket.destroy();
    }
    await new Promise(resolve => server.close(resolve));
  }
});

test("bounds unacknowledged records when the brain stops responding", async () => {
  const sessions = [];
  const server = net.createServer(client => {
    const session = { socket: client, messages: [] };
    sessions.push(session);
    const sessionIndex = sessions.length;
    client.setEncoding("utf8");
    let pending = "";
    client.on("data", chunk => {
      pending += chunk;
      let boundary;
      while ((boundary = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, boundary);
        pending = pending.slice(boundary + 1);
        if (!line) continue;
        const message = JSON.parse(line);
        session.messages.push(message);
        if (sessionIndex === 1 && message.payload?.event_type === "run_started") {
          // Startup is acknowledged, but the next observation is not.
          client.write(JSON.stringify({
            ok: true, sequence: message.sequence, record_id: 1
          }) + "\n");
        } else if (sessionIndex === 1 && message.message_type === "observation") {
          client.destroy();
        } else if (sessionIndex !== 1) {
          client.write(JSON.stringify({
            ok: true, sequence: message.sequence,
            record_id: session.messages.length
          }) + "\n");
        }
      }
    });
  });

  const port = await listen(server);
  const bridge = createMemoryBridge({
    port,
    agentId: "memory-bridge-backpressure-test",
    retryDelayMs: 60,
    maxUnacknowledged: 2
  });

  try {
    await bridge.connect();
    await waitFor(
      () => bridge.connected && bridge.pendingAcknowledgements === 0,
      "The startup event was not acknowledged."
    );

    assert.equal(bridge.send("event", { event_type: "pending_event" }), true);
    assert.equal(bridge.send("observation", { observation_id: "pending_observation" }), true);
    assert.equal(bridge.pendingAcknowledgements, 2);
    assert.equal(bridge.send("event", { event_type: "overflow_event" }), false);
    assert.equal(bridge.droppedMessages, 1);

    await waitFor(
      () => sessions.length >= 2 && sessions[1].messages.some(message =>
        message.payload?.event_type === "memory_bridge_reconnected"
      ) && bridge.connected,
      "The bridge did not reconnect after the pending queue filled."
    );

    const reconnect = sessions[1].messages.find(message =>
      message.payload?.event_type === "memory_bridge_reconnected"
    );
    assert.deepEqual(reconnect.payload.dropped_while_disconnected, {
      messages: 1,
      observations: 0,
      events: 1
    });
    assert.deepEqual(reconnect.payload.unacknowledged_at_disconnect, {
      messages: 2,
      observations: 1,
      events: 1
    });
    assert.ok(bridge.pendingAcknowledgements <= 2);
  } finally {
    bridge.close();
    for (const session of sessions) {
      if (!session.socket.destroyed) session.socket.destroy();
    }
    await new Promise(resolve => server.close(resolve));
  }
});

test("treats a false socket.write result as accepted backpressure, not a dropped message", async () => {
  const { EventEmitter } = require("node:events");
  class BackpressuredSocket extends EventEmitter {
    constructor() {
      super();
      this.destroyed = false;
      this.writable = true;
      this.lines = [];
    }
    setNoDelay() {}
    write(line) {
      this.lines.push(JSON.parse(line));
      // Node's false return means bytes were queued, not rejected.
      return false;
    }
    end() {
      this.writable = false;
      this.destroyed = true;
      this.emit("close");
    }
    destroy() {
      this.destroyed = true;
      this.writable = false;
      this.emit("close");
    }
  }

  const socket = new BackpressuredSocket();
  const bridge = createMemoryBridge({
    net: {
      createConnection() {
        queueMicrotask(() => socket.emit("connect"));
        return socket;
      }
    }
  });

  try {
    await bridge.connect();
    assert.equal(bridge.send("observation", { observation_id: "queued" }), true);
    const message = socket.lines.find(entry =>
      entry.message_type === "observation"
    );
    assert.ok(message);
    assert.equal(bridge.lastSequence, message.sequence);
    assert.equal(bridge.droppedMessages, 0);
    assert.equal(bridge.pendingAcknowledgements, 2);

    socket.emit("data", JSON.stringify({
      ok: true,
      sequence: message.sequence,
      record_id: 2
    }) + "\n");
    assert.equal(bridge.pendingAcknowledgements, 1);
  } finally {
    bridge.close();
  }
});

test("keeps delivery counters until the reconnect report is acknowledged and retries after backpressure", async () => {
  const sessions = [];
  const server = net.createServer(client => {
    const session = { socket: client, messages: [] };
    sessions.push(session);
    client.setEncoding("utf8");
    let pending = "";
    client.on("data", chunk => {
      pending += chunk;
      let boundary;
      while ((boundary = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, boundary);
        pending = pending.slice(boundary + 1);
        if (!line) continue;
        const message = JSON.parse(line);
        session.messages.push(message);
        if (message.payload?.event_type === "run_started") {
          client.write(JSON.stringify({
            ok: true, sequence: message.sequence, record_id: 1
          }) + "\n");
        } else if (message.payload?.event_type === "memory_bridge_reconnected") {
          const reportsSeen = session.messages.filter(entry =>
            entry.payload?.event_type === "memory_bridge_reconnected"
          ).length;
          if (reportsSeen > 1) {
            client.write(JSON.stringify({
              ok: true, sequence: message.sequence, record_id: reportsSeen + 1
            }) + "\n");
          }
        }
      }
    });
  });

  const port = await listen(server);
  const bridge = createMemoryBridge({
    port,
    agentId: "memory-bridge-report-ack-test",
    maxUnacknowledged: 1
  });

  try {
    assert.equal(
      bridge.send("observation", { observation_id: "offline_before_first_connect" }),
      false
    );
    assert.equal(bridge.droppedMessages, 1);

    await bridge.connect();
    await waitFor(
      () => sessions.length === 1 && sessions[0].messages.some(message =>
        message.payload?.event_type === "memory_bridge_reconnected"
      ) && bridge.pendingAcknowledgements === 1,
      "The bridge did not send its initial delivery report."
    );

    const firstReport = sessions[0].messages.find(message =>
      message.payload?.event_type === "memory_bridge_reconnected"
    );
    assert.deepEqual(firstReport.payload.dropped_while_disconnected, {
      messages: 2,
      observations: 1,
      events: 1
    });

    // Add a new local drop while the first report is still unacknowledged.
    assert.equal(bridge.send("event", { event_type: "drop_while_report_pending" }), false);
    assert.equal(bridge.droppedMessages, 3);
    sessions[0].socket.write(JSON.stringify({
      ok: true,
      sequence: firstReport.sequence,
      record_id: 2
    }) + "\n");

    await waitFor(
      () => sessions[0].messages.filter(message =>
        message.payload?.event_type === "memory_bridge_reconnected"
      ).length === 2 && bridge.pendingAcknowledgements === 0,
      "The bridge did not report the additional drop after the first report was acknowledged."
    );

    const reports = sessions[0].messages.filter(message =>
      message.payload?.event_type === "memory_bridge_reconnected"
    );
    assert.deepEqual(reports[1].payload.dropped_while_disconnected, {
      messages: 1,
      observations: 0,
      events: 1
    });
    assert.equal(bridge.droppedMessages, 0);
  } finally {
    bridge.close();
    for (const session of sessions) {
      if (!session.socket.destroyed) session.socket.destroy();
    }
    await new Promise(resolve => server.close(resolve));
  }
});
