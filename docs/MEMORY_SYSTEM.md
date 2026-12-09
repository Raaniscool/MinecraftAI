# MINEBRAIN Memory System

The SQLite experience store remains part of the fast-track prototype. The integrated neural brain now uses it directly, so the earlier standalone storage-only server is no longer the recommended launch path.

## Components

- brain/server.py receives observations and events, runs the neural policy, and returns the selected action.
- brain/agent.py loads or creates the ActorCritic checkpoint and samples actions.
- memory/store.py validates and stores observations, events, neural decisions, completed transitions, and PPO training metrics.
- memory/inspect.py displays saved runs, records, and decisions.
- data/minebrain_memory.sqlite3 stores local experience data.
- checkpoints/minebrain_actor_critic_v2.pt stores the frozen schema-v2 baseline.
- checkpoints/minebrain_ppo_v2.pt stores the trained policy and optimizer state separately.

## Run commands

Start the neural brain first:

    cd "$HOME\Documents\MinecraftAI"
    .\.venv\Scripts\python.exe -m brain.server

Then, in a second PowerShell window, start the Mineflayer body:

    cd "$HOME\Documents\MinecraftAI"
    node .\src\body_agent.js

Inspect saved memory in a third PowerShell window:

    cd "$HOME\Documents\MinecraftAI"
    .\.venv\Scripts\python.exe -m memory.inspect

Run the automated tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

See docs/FAST_TRACK_PROTOTYPE.md for the full setup, stop, and restart procedure.

## Persistence boundaries

- Every body process creates a new run ID. The agent ID remains minebrain-001.
- Observations and events are written to SQLite with protocol and sequence validation.
- Each observation receives a neural decision stored in a separate decisions table row.
- Once the next observation arrives, the prior action is finalized as a transition with reward, next observation, and terminal flag.
- The first exploration objective rewards new 4x4 X/Z cells and applies small step, health, hunger, and death costs.
- PPO uses clipped policy updates with GAE; default rollout size is 32 transitions and a clean run-end flushes batches of at least 8.
- The initial model checkpoint is stored separately from the experience database.
- Existing schema version 1 databases are upgraded additively to schema version 2.
- A clean body shutdown sends run_ended. Forced termination may leave the run marked active.
- The bridge listens only on 127.0.0.1. Do not expose it to a LAN or the public internet.

## Memory is not learning

The SQLite database records inputs, events, selected actions, completed transitions, and PPO metrics. The default brain server trains a separate ActorCritic policy using the spatial-novelty reward described in docs/LEARNING_EXPERIMENT.md. The original untrained baseline is never overwritten. A single PPO update does not prove that the agent has learned useful exploration; compare trained and baseline policies across repeated runs.

## Legacy storage-only server

memory.server remains available for isolated storage tests from the earlier milestone. Do not run it at the same time as brain.server because both use port 8765 by default.
