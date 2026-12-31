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
          // Simulate a brain restart / dropped TCP connection after startup.
          client.end();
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
