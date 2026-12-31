"use strict";

const net = require("node:net");
const crypto = require("node:crypto");

const PROTOCOL_VERSION = 1;

function createMemoryBridge(options = {}) {
  const host = options.host || "127.0.0.1";
  const port = Number(options.port) || 8765;
  const agentId = options.agentId || "minebrain-001";
  const retryDelayMs = Math.max(50, Math.min(30000, Number(options.retryDelayMs) || 1000));
  const maxUnacknowledged = Number.isFinite(Number(options.maxUnacknowledged))
    ? Math.max(1, Math.min(5000, Math.floor(Number(options.maxUnacknowledged))))
    : 500;
  const netApi = options.net || net;

  let socket = null;
  let connected = false;
  let connecting = false;
  let connectPromise = null;
  let reconnectTimer = null;
  let reconnectAttempts = 0;
  let closed = false;
  let hasConnectedBefore = false;
  let sequence = 0;
  let runId = createRunId();
  let responseBuffer = "";
  let droppedMessages = 0;
  let droppedObservations = 0;
  let droppedEvents = 0;
  let unacknowledgedAtDisconnectMessages = 0;
  let unacknowledgedAtDisconnectObservations = 0;
  let unacknowledgedAtDisconnectEvents = 0;
  let pendingDeliveryReportSequence = null;
  let pendingDeliveryReportCounts = null;
  let deliveryReportRetryBlocked = false;
  // A successful socket.write() only means Node accepted bytes into its
  // buffer. Keep records pending until the brain acknowledges persistence.
  const unacknowledged = new Map();

  function countDropped(messageType) {
    droppedMessages += 1;
    if (messageType === "observation") droppedObservations += 1;
    else droppedEvents += 1;
  }

  function markUnacknowledgedAtDisconnect() {
    // TCP may have delivered a record and SQLite may have committed it even
    // if its ACK was lost. Report this as uncertain, not confirmed loss.
    for (const message of unacknowledged.values()) {
      unacknowledgedAtDisconnectMessages += 1;
      if (message.messageType === "observation") {
        unacknowledgedAtDisconnectObservations += 1;
      } else {
        unacknowledgedAtDisconnectEvents += 1;
      }
    }
    unacknowledged.clear();
  }
  function clearDeliveryCounters() {
    droppedMessages = 0;
    droppedObservations = 0;
    droppedEvents = 0;
    unacknowledgedAtDisconnectMessages = 0;
    unacknowledgedAtDisconnectObservations = 0;
    unacknowledgedAtDisconnectEvents = 0;
    pendingDeliveryReportSequence = null;
    pendingDeliveryReportCounts = null;
    deliveryReportRetryBlocked = false;
  }

  function clearAcknowledgedDeliveryCounters() {
    const reported = pendingDeliveryReportCounts;
    if (!reported) return;
    droppedMessages = Math.max(0, droppedMessages - reported.droppedMessages);
    droppedObservations = Math.max(0, droppedObservations - reported.droppedObservations);
    droppedEvents = Math.max(0, droppedEvents - reported.droppedEvents);
    unacknowledgedAtDisconnectMessages = Math.max(
      0,
      unacknowledgedAtDisconnectMessages - reported.unacknowledgedMessages
    );
    unacknowledgedAtDisconnectObservations = Math.max(
      0,
      unacknowledgedAtDisconnectObservations - reported.unacknowledgedObservations
    );
    unacknowledgedAtDisconnectEvents = Math.max(
      0,
      unacknowledgedAtDisconnectEvents - reported.unacknowledgedEvents
    );
    pendingDeliveryReportSequence = null;
    pendingDeliveryReportCounts = null;
    deliveryReportRetryBlocked = false;
  }

  function hasDeliveryCounters() {
    return droppedMessages > 0 || unacknowledgedAtDisconnectMessages > 0;
  }

  function sendPendingDeliveryReport() {
    if (
      !connected ||
      pendingDeliveryReportSequence !== null ||
      deliveryReportRetryBlocked ||
      !hasDeliveryCounters()
    ) return false;

    const reportedCounts = {
      droppedMessages,
      droppedObservations,
      droppedEvents,
      unacknowledgedMessages: unacknowledgedAtDisconnectMessages,
      unacknowledgedObservations: unacknowledgedAtDisconnectObservations,
      unacknowledgedEvents: unacknowledgedAtDisconnectEvents
    };
    const deliveryReport = {};
    if (reportedCounts.droppedMessages > 0) {
      deliveryReport.dropped_while_disconnected = {
        messages: reportedCounts.droppedMessages,
        observations: reportedCounts.droppedObservations,
        events: reportedCounts.droppedEvents
      };
    }
    if (reportedCounts.unacknowledgedMessages > 0) {
      deliveryReport.unacknowledged_at_disconnect = {
        messages: reportedCounts.unacknowledgedMessages,
        observations: reportedCounts.unacknowledgedObservations,
        events: reportedCounts.unacknowledgedEvents
      };
    }

    const reportAccepted = send("event", {
      event_type: "memory_bridge_reconnected",
      ...deliveryReport,
      timestamp: new Date().toISOString()
    });
    if (reportAccepted) {
      pendingDeliveryReportSequence = sequence;
      pendingDeliveryReportCounts = reportedCounts;
    }
    return reportAccepted;
  }

  let actionHandler =
    typeof options.onAction === "function" ? options.onAction : null;

  function createRunId() {
    const timestamp = new Date().toISOString().replace(/[-:.TZ]/g, "");
    return "run-" + timestamp + "-" + crypto.randomUUID().slice(0, 8);
  }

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
          const rejectedSequence = Number.isInteger(response.sequence)
            ? response.sequence
            : unacknowledged.keys().next().value;
          const rejected = unacknowledged.get(rejectedSequence);
          if (rejected) {
            unacknowledged.delete(rejectedSequence);
            countDropped(rejected.messageType);
            if (rejectedSequence === pendingDeliveryReportSequence) {
              pendingDeliveryReportSequence = null;
              pendingDeliveryReportCounts = null;
              deliveryReportRetryBlocked = true;
            }
          }
          console.error(
            "[BRAIN] Python rejected message sequence",
            response.sequence,
            ":",
            response.error || "Unknown error"
          );
          continue;
        }

        if (Number.isInteger(response.sequence)) {
          unacknowledged.delete(response.sequence);
          if (response.sequence === pendingDeliveryReportSequence) {
            clearAcknowledgedDeliveryCounters();
          }
          // A previously full queue may now have room for a report, and
          // counters may have grown while an earlier report was in flight.
          sendPendingDeliveryReport();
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
    if (messageType !== "observation" && messageType !== "event") {
      throw new TypeError("Unsupported message type: " + messageType);
    }
    if (closed) return false;
    if (!connected || !socket || socket.destroyed || !socket.writable) {
      countDropped(messageType);
      return false;
    }
    // Do not allow a stalled brain to create an unbounded TCP buffer or
    // acknowledgement map. Drop the newest record and report it on reconnect.
    if (unacknowledged.size >= maxUnacknowledged) {
      countDropped(messageType);
      return false;
    }

    const nextSequence = sequence + 1;
    const message = {
      protocol_version: PROTOCOL_VERSION,
      message_type: messageType,
      agent_id: agentId,
      run_id: runId,
      sequence: nextSequence,
      sent_at_ms: Date.now(),
      payload
    };

    let line;
    try {
      line = JSON.stringify(message) + "\n";
    } catch (error) {
      countDropped(messageType);
      console.error("[BRAIN] Could not serialize record:", error.message);
      return false;
    }

    try {
      // Node returns false when the data was queued but the writable buffer
      // reached its high-water mark. The record was still accepted, so this
      // API returns true and tracks it until the application-level ACK.
      unacknowledged.set(nextSequence, { messageType });
      socket.write(line);
      sequence = nextSequence;
      return true;
    } catch (error) {
      unacknowledged.delete(nextSequence);
      countDropped(messageType);
      console.error("[BRAIN] Could not send record:", error.message);
      return false;
    }
  }

  function scheduleReconnect() {
    if (closed || !hasConnectedBefore || reconnectTimer || connecting || connected) return;
    const delayMs = Math.min(30000, retryDelayMs * (2 ** Math.min(reconnectAttempts, 5)));
    reconnectAttempts += 1;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      establishConnection(true).catch(error => {
        if (!closed) {
          console.error("[BRAIN] Reconnection attempt failed:", error.message);
          scheduleReconnect();
        }
      });
    }, delayMs);
    if (typeof reconnectTimer.unref === "function") reconnectTimer.unref();
  }

  function establishConnection(isReconnect) {
    if (closed) return Promise.reject(new Error("Memory bridge is closed."));
    if (connected) return Promise.resolve();
    if (connecting && connectPromise) return connectPromise;

    connecting = true;
    connectPromise = new Promise((resolve, reject) => {
      let client;
      try {
        client = netApi.createConnection({ host, port });
      } catch (error) {
        connecting = false;
        connectPromise = null;
        reject(error);
        return;
      }

      socket = client;
      let settled = false;

      client.once("close", () => {
        const wasConnected = connected;
        if (socket === client) socket = null;
        connected = false;
        connecting = false;
        connectPromise = null;
        responseBuffer = "";
        if (wasConnected && !closed) {
          // Anything accepted by TCP but not acknowledged by the brain may
          // not have reached SQLite. Report it with the next run's reconnect
          // event rather than silently treating socket.write() as a commit.
          markUnacknowledgedAtDisconnect();
          pendingDeliveryReportSequence = null;
          pendingDeliveryReportCounts = null;
          deliveryReportRetryBlocked = false;
          console.error("[BRAIN] Python brain disconnected unexpectedly.");
        }
        scheduleReconnect();
      });

      const initialError = error => {
        if (!settled) {
          settled = true;
          connecting = false;
          connectPromise = null;
          if (socket === client) socket = null;
          client.destroy();
          reject(error);
          return;
        }

        console.error("[BRAIN] Connection error:", error.message);
        if (!client.destroyed) client.destroy();
      };
      client.once("error", initialError);

      client.once("connect", () => {
        if (closed) {
          settled = true;
          connecting = false;
          client.destroy();
          resolve();
          return;
        }

        settled = true;
        connecting = false;
        connected = true;
        client.setNoDelay(true);
        client.removeListener("error", initialError);
        client.on("error", error => {
          console.error("[BRAIN] Connection error:", error.message);
          if (!client.destroyed) client.destroy();
        });
        client.on("data", handleResponses);

        if (hasConnectedBefore) {
          // The server marks a disconnected run as interrupted. A reconnect
          // must therefore start a new run with a fresh sequence namespace.
          runId = createRunId();
          sequence = 0;
        }
        hasConnectedBefore = true;
        reconnectAttempts = 0;

        console.log(
          isReconnect
            ? "[BRAIN] Reconnected to Python neural brain."
            : "[BRAIN] Connected to Python neural brain."
        );
        send("event", {
          event_type: "run_started",
          timestamp: new Date().toISOString(),
          node_version: process.version,
          reconnected: isReconnect
        });

        sendPendingDeliveryReport();
        resolve();
      });
    });

    return connectPromise;
  }

  function connect() {
    return establishConnection(false).catch(error => {
      throw new Error(
        "Could not connect to the Python brain at " +
        host + ":" + port + ". Start it with " +
        '".\\.venv\\Scripts\\python.exe -m brain.server". ' +
        error.message
      );
    });
  }

  function close() {
    if (closed) return;
    if (connected) {
      send("event", {
        event_type: "run_ended",
        timestamp: new Date().toISOString()
      });
    }

    closed = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }

    const activeSocket = socket;
    connected = false;
    if (activeSocket && !activeSocket.destroyed) {
      if (activeSocket.writable && hasConnectedBefore) activeSocket.end();
      else activeSocket.destroy();
    }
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
    },
    get connected() {
      return connected;
    },
    get droppedMessages() {
      return droppedMessages;
    },
    get pendingAcknowledgements() {
      return unacknowledged.size;
    }
  };
}

module.exports = { createMemoryBridge };
