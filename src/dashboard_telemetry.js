"use strict";

const net = require("node:net");

function createDashboardTelemetryClient(options = {}) {
  const host = options.host || "127.0.0.1";
  const port = Number(options.port || process.env.MINEBRAIN_DASHBOARD_TELEMETRY_PORT || 8766);
  const maxQueueSize = Math.max(1, Number(options.maxQueueSize) || 500);
  const retryDelayMs = Math.max(100, Number(options.retryDelayMs) || 1000);
  const netApi = options.net || net;

  let socket = null;
  let reconnectTimer = null;
  let connecting = false;
  let connected = false;
  let closed = false;
  let droppedRecords = 0;
  const queue = [];

  function scheduleReconnect() {
    if (closed || reconnectTimer || connecting || socket || !queue.length) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, retryDelayMs);
    if (typeof reconnectTimer.unref === "function") reconnectTimer.unref();
  }

  function flush() {
    if (!connected || !socket || socket.destroyed || !socket.writable) return;
    while (queue.length && socket && socket.writable) {
      const line = queue.shift();
      if (!socket.write(line)) {
        socket.once("drain", flush);
        return;
      }
    }
  }

  function connect() {
    if (closed || connecting || socket) return;
    connecting = true;

    let client;
    try {
      client = netApi.createConnection({ host, port });
    } catch {
      connecting = false;
      scheduleReconnect();
      return;
    }

    socket = client;
    if (typeof client.setNoDelay === "function") client.setNoDelay(true);

    client.once("connect", () => {
      connecting = false;
      connected = true;
      flush();
    });

    client.on("error", () => {
      // The Dashboard may not be open yet. Keep the queued events and retry.
      if (client && !client.destroyed) client.destroy();
    });

    client.once("close", () => {
      if (socket === client) socket = null;
      connecting = false;
      connected = false;
      scheduleReconnect();
    });
  }

  function send(envelope) {
    if (closed) return false;
    let line;
    try {
      line = JSON.stringify(envelope) + "\n";
    } catch {
      return false;
    }

    queue.push(line);
    if (queue.length > maxQueueSize) {
      const dropped = queue.length - maxQueueSize;
      queue.splice(0, dropped);
      droppedRecords += dropped;
    }
    connect();
    flush();
    return true;
  }

  function close() {
    closed = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    queue.length = 0;
    if (socket && !socket.destroyed) socket.end();
    socket = null;
    connected = false;
  }

  return {
    send,
    close,
    get pendingCount() {
      return queue.length;
    },
    get droppedRecords() {
      return droppedRecords;
    }
  };
}

module.exports = { createDashboardTelemetryClient };
