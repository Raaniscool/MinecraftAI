"use strict";

const net = require("node:net");
const crypto = require("node:crypto");

const PROTOCOL_VERSION = 1;

function createMemoryBridge(options = {}) {
  const host = options.host || "127.0.0.1";
  const port = options.port || 8765;
  const agentId = options.agentId || "minebrain-001";
  const timestamp = new Date().toISOString().replace(/[-:.TZ]/g, "");
  const runId = "run-" + timestamp + "-" + crypto.randomUUID().slice(0, 8);

  let socket = null;
  let connected = false;
  let closed = false;
  let sequence = 0;
  let responseBuffer = "";

  function handleResponses(chunk) {
    responseBuffer += chunk;

    while (true) {
      const newlineIndex = responseBuffer.indexOf("\n");
      if (newlineIndex === -1) break;

      const line = responseBuffer.slice(0, newlineIndex);
      responseBuffer = responseBuffer.slice(newlineIndex + 1);

      if (!line.trim()) continue;

      try {
        const response = JSON.parse(line);
        if (!response.ok) {
          console.error(
            "[MEMORY] Python rejected a record:",
            response.error || "Unknown storage error"
          );
        }
      } catch (error) {
        console.error("[MEMORY] Invalid response from Python:", error.message);
      }
    }
  }

  function send(messageType, payload) {
    if (!connected || !socket || socket.destroyed || closed) {
      console.error("[MEMORY] Cannot save record: bridge is not connected.");
      return false;
    }

    if (messageType !== "observation" && messageType !== "event") {
      throw new TypeError("Unsupported memory message type: " + messageType);
    }

    const message = {
      protocol_version: PROTOCOL_VERSION,
      message_type: messageType,
      agent_id: agentId,
      run_id: runId,
      sequence: ++sequence,
      sent_at_ms: Date.now(),
      payload
    };

    let encoded;
    try {
      encoded = JSON.stringify(message);
    } catch (error) {
      console.error("[MEMORY] Could not encode record:", error.message);
      return false;
    }

    return socket.write(encoded + "\n");
  }

  function connect() {
    return new Promise((resolve, reject) => {
      socket = net.createConnection({ host, port });
      let settled = false;

      const handleError = error => {
        if (!settled) {
          settled = true;
          reject(
            new Error(
              "Could not connect to the Python memory server at " +
              host + ":" + port + ". Start it with " +
              '".\\.venv\\Scripts\\python.exe -m memory.server". ' +
              error.message
            )
          );
        } else {
          console.error("[MEMORY] Bridge connection error:", error.message);
        }
      };

      socket.on("error", handleError);

      socket.once("connect", () => {
        settled = true;
        connected = true;
        socket.removeListener("error", handleError);
        socket.on("error", error => {
          console.error("[MEMORY] Bridge connection error:", error.message);
        });
        socket.on("data", handleResponses);
        socket.on("close", () => {
          connected = false;
          if (!closed) {
            console.error("[MEMORY] Python memory server disconnected.");
          }
        });

        console.log("[MEMORY] Connected to Python memory server.");
        send("event", {
          event_type: "run_started",
          timestamp: new Date().toISOString(),
          node_version: process.version
        });
        resolve();
      });
    });
  }

  function close() {
    if (!socket || socket.destroyed || closed) return;

    send("event", {
      event_type: "run_ended",
      timestamp: new Date().toISOString()
    });

    closed = true;
    socket.end();
  }

  return {
    connect,
    send,
    close,
    agentId,
    runId
  };
}

module.exports = { createMemoryBridge };
