# MINEBRAIN Memory System

The integrated neural brain uses a local SQLite database for observations, events, decisions, completed transitions, and PPO training metrics.

## Components

- `brain/server.py` receives observations and events, runs the neural policy, and returns selected actions.
- `brain/agent.py` loads or creates the ActorCritic checkpoint and samples actions.
- `brain/ppo.py` trains from an in-memory on-policy rollout.
- `memory/store.py` validates and stores experience records and transition metadata.
- `memory/cognitive.py` maintains bounded working memory, learns semantic entity/outcome associations, and indexes salient episodic references.
- `memory/inspect.py` summarizes saved runs, records, decisions, and training updates.
- `memory/optimize.py` creates a verified backup and compacts legacy transition storage.
- `data/minebrain_memory.sqlite3` stores local experience data.
- `checkpoints/minebrain_actor_critic_v6.pt` stores the memory-aware baseline.
- `checkpoints/minebrain_ppo_v6.pt` stores trained model weights and optimizer state.
- Existing v5 checkpoints are preserved and migrated by widening the policy input with zero-initialized memory features.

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

Run the Python tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v
    .\.venv\Scripts\python.exe -m unittest discover -s tests_python -v

## Experience storage schema 6

- Each observation and event is stored once in `records`, identified by agent, run, and sequence number.
- Each decision references the observation sequence that produced it.
- Each completed transition stores action, reward, terminal status, and the sequence numbers of its previous and next observations.
- Observation payloads are not copied into transition rows. The original payloads remain available in `records` and can be retrieved by joining on agent ID, run ID, and sequence.
- Training metrics remain in `training_updates`.
- `entity_associations` stores compact learned co-occurrence statistics by entity registry ID.
- `important_episodes` stores capped references to salient records without duplicating observation payloads. `episode_entity_links` indexes those episodes by the entity types visible in each originating observation for compact associative recall.
- No raw experience records are automatically deleted by the schema upgrade.

### Compacting an existing schema 4 database

Stop the body agent and Python brain before maintenance. The updated brain intentionally refuses to open a legacy database that still contains duplicated transition JSON.

Run:

    cd "$HOME\Documents\MinecraftAI"
    .\.venv\Scripts\python.exe -m memory.optimize

The command creates a verified backup beside the database, migrates transition rows to sequence references, checks SQLite integrity and foreign keys, then runs `VACUUM` to reclaim unused pages. By default, the backup is named `minebrain_memory.pre-compact.sqlite3`. Keep that backup until the updated MINEBRAIN has run successfully and the Dashboard shows the expected data.

The maintenance command needs enough free disk space for a full backup and migration overhead. It will refuse to proceed if available disk space is too low. It will also refuse to overwrite an existing backup unless `--overwrite-backup` is explicitly supplied.

## Persistence boundaries

- Each body process creates a new run ID. The agent ID remains `minebrain-001`.
- Observations and events are written to SQLite with protocol and sequence validation.
- Every observation receives a neural decision stored in the `decisions` table.
- When the next observation arrives, the prior action is finalized as a transition.
- Terminal transitions can have a null next-observation sequence; their originating observation is still preserved.
- The initial exploration objective rewards newly visited 4x4 X/Z cells and applies small step, health, hunger, and death costs.
- PPO uses clipped policy updates with GAE. The default rollout size is 32 transitions and a clean run-end flushes batches of at least 8.
- The initial baseline checkpoint and trained checkpoint are stored separately.
- The bridge listens only on `127.0.0.1`. Do not expose it to a LAN or the public internet.

## Hierarchical cognitive memory

The working, episodic, semantic, and procedural layers are described in [HIERARCHICAL_MEMORY.md](HIERARCHICAL_MEMORY.md). The neural policy receives ten summary memory features, including recalled-episode signals, plus four learned semantic and episodic features aligned with each of its eight nearest-entity slots. These describe learned associations and uncertainty; they do not trigger prewritten action priorities.

## Memory is not the same as learning

SQLite records observations, events, selected actions, completed transitions, and training metrics. PPO trains the neural policy from its current in-memory on-policy rollout. Historical SQLite transitions are retained for analysis and future memory systems; they are not automatically replayed into PPO after a restart because stale on-policy samples cannot safely be treated as fresh PPO data.

A recorded training update proves that the optimizer ran, not that the policy learned useful behavior. Compare trained and baseline policies across repeated runs, inspect checkpoint timestamps, and evaluate survival and task outcomes.

The Dashboard has a separate baseline setting. Baseline mode intentionally freezes PPO updates; leave it disabled when the intention is to train.
