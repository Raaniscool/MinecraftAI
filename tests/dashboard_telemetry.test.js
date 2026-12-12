"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const net = require("node:net");
const { createDashboardTelemetryClient } = require("../src/dashboard_telemetry");

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.removeListener("error", reject);
      resolve(server.address().port);
    });
  });
}

test("sends structured body events to the local Dashboard receiver", async () => {
  const received = [];
  const server = net.createServer(socket => {
    socket.setEncoding("utf8");
    let pending = "";
    socket.on("data", chunk => {
      pending += chunk;
      let boundary;
      while ((boundary = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, boundary);
        pending = pending.slice(boundary + 1);
        if (line) received.push(JSON.parse(line));
      }
    });
  });

  const port = await listen(server);
  const client = createDashboardTelemetryClient({ port, retryDelayMs: 100 });
  try {
    client.send({
      type: "event",
      payload: {
        event_type: "inventory_snapshot",
        data: { slots: [{ slot: 0, item: null }] }
      }
    });

    await new Promise((resolve, reject) => {
      const deadline = setTimeout(() => reject(new Error("Telemetry was not received.")), 2000);
      const poll = setInterval(() => {
        if (received.length) {
          clearTimeout(deadline);
          clearInterval(poll);
          resolve();
        }
      }, 10);
    });

    assert.equal(received.length, 1);
    assert.equal(received[0].payload.event_type, "inventory_snapshot");
    assert.equal(received[0].payload.data.slots.length, 1);
  } finally {
    client.close();
    await new Promise(resolve => server.close(resolve));
  }
});
