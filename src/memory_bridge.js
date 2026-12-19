"use strict";

const net = require("node:net");
const crypto = require("node:crypto");

const PROTOCOL_VERSION = 1;

function createMemoryBridge(options = {}) {
  const host = "127.0.0.1";
  const port = options.port || 8765;
  const agentId = options.agentId || "minebrain-001";
  const timestamp = new Date().toISOString().replace(/[-:.TZ]/g, "");
  const runId = "run-" + timestamp + "-" + crypto.randomUUID().slice(0, 8);

  let socket = null;
  let connected = false;
  let closed = false;
  let sequence = 0;
  let responseBuffer = "";
  let actionHandler =
    typeof options.onAction === "function" ? options.onAction : null;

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
            "[BRAIN] Python rejected message sequence",
            response.sequence,
            ":",
            response.error || "Unknown error"
          );
          continue;
        }

        if (response.action && actionHandler) {
          try {
            actionHandler(
              response.action,
              response.policy || null,
              response.sequence
            );
          } catch (error) {
            console.error("[BODY] Action handler failed:", error.message);
          }
        }
      } catch (error) {
        console.error("[BRAIN] Invalid response from Python:", error.message);
      }
    }
  }

  function send(messageType, payload) {
    if (!connected || !socket || socket.destroyed || closed) {
      console.error("[BRAIN] Cannot send record: brain connection is not open.");
      return false;
    }

    if (messageType !== "observation" && messageType !== "event") {
      throw new TypeError("Unsupported message type: " + messageType);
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

    try {
      return socket.write(JSON.stringify(message) + "\n");
    } catch (error) {
      console.error("[BRAIN] Could not send record:", error.message);
      return false;
    }
  }

  function connect() {
    return new Promise((resolve, reject) => {
      socket = net.createConnection({ host, port });
      let settled = false;

      const handleError = error => {
        if (!settled) {
          settled = true;
          socket.destroy();
          reject(
            new Error(
              "Could not connect to the Python brain at " +
              host + ":" + port + ". Start it with " +
              '".\\.venv\\Scripts\\python.exe -m brain.server". ' +
              error.message
            )
          );
        } else {
          console.error("[BRAIN] Connection error:", error.message);
        }
      };

      socket.once("error", handleError);

      socket.once("connect", () => {
        settled = true;
        connected = true;
        socket.setNoDelay(true);
        socket.removeListener("error", handleError);
        socket.on("error", error => {
          console.error("[BRAIN] Connection error:", error.message);
        });
        socket.on("data", handleResponses);
        socket.on("close", () => {
          connected = false;
          if (!closed) {
            console.error("[BRAIN] Python brain disconnected unexpectedly.");
          }
        });

        console.log("[BRAIN] Connected to Python neural brain.");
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
    setActionHandler(handler) {
      if (typeof handler !== "function") {
        throw new TypeError("Action handler must be a function.");
      }
      actionHandler = handler;
    },
    get agentId() {
      return agentId;
    },
    get runId() {
      return runId;
    },
    get lastSequence() {
      return sequence;
    }
  };
}

module.exports = { createMemoryBridge };
