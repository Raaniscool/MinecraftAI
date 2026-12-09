# MINEBRAIN Memory System

This milestone adds persistent recording only. It does not train the policy or make
MINEBRAIN understand the events it records.

## Components

- src/body_memory.js collects observations and game events from Mineflayer.
- src/memory_bridge.js sends versioned JSON Lines messages over TCP.
- memory/server.py accepts messages on 127.0.0.1:8765 and writes them to SQLite.
- memory/store.py validates messages and manages the database schema.
- memory/inspect.py displays a read-only summary of saved records.
- data/minebrain_memory.sqlite3 is the local runtime database; it is excluded from Git.

## Start the recorder

Open a PowerShell window in the repository and start the Python memory receiver:

```powershell
cd "$HOME\Documents\MinecraftAI"
.\.venv\Scripts\python.exe -m memory.server
```

Leave that window open. It must print that it is listening on 127.0.0.1:8765.

In a second PowerShell window, start the Minecraft body:

```powershell
cd "$HOME\Documents\MinecraftAI"
node .\src\body.js
```

The Node bridge uses a fixed local address and does not listen for incoming connections.
Start the memory receiver before the body. The body should refuse to start if the
receiver cannot be reached.

## Inspect saved memory

After observations and events have been recorded, open another PowerShell window and run:

```powershell
cd "$HOME\Documents\MinecraftAI"
.\.venv\Scripts\python.exe -m memory.inspect
```

The summary reports agent IDs, runs, observations, events, and a short description
of the latest records.

## Run the storage tests

```powershell
cd "$HOME\Documents\MinecraftAI"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use a temporary database, not the live MINEBRAIN memory file.

## Data and recovery notes

- Each body process creates a new run ID. The agent ID remains minebrain-001.
- Every message has a protocol version and a sequence number. Duplicate sequence
  numbers are rejected instead of being silently counted twice.
- Each message is committed to SQLite before the receiver acknowledges it.
- WAL mode and a database busy timeout are enabled.
- A clean body shutdown sends a run_ended event. A forced process termination can
  leave the run marked active; this is useful evidence that the run ended
  unexpectedly rather than appearing complete.
- The bridge is bound to loopback only. Do not change it to 0.0.0.0, port-forward
  it, or expose it to another device.
- Observations and event records are not training data until a later experiment
  defines how to sample them and what objective to learn.
