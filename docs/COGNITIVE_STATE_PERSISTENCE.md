# Persistent Cognitive Subsystem State

## Purpose

The world-model predictor and intrinsic-motivation tracker can serialize their
current state, but serialization alone does not preserve learning across sessions.
This module stores compact JSON snapshots in SQLite, associated with a specific
agent and subsystem.

## Stored systems

- transition_outcome_model: online outcome moments, action/context support, and
  model configuration.
- intrinsic_motivation: bounded context novelty counts and prediction-error trends.

Each subsystem has an explicit state version. The module rejects a snapshot whose
version does not match the supported subsystem version. The subsystem's own
from_state_dict method performs the deeper structural validation after loading.

## Database design

The additive table cognitive_state_snapshots contains:
- agent_id and subsystem as the composite primary key,
- state_version,
- monotonically increasing revision,
- canonical JSON state,
- update timestamp.

The table has a foreign key to agents. It does not change PRAGMA user_version or
rewrite any existing records.

Snapshots are limited to 4 MiB and must be valid finite JSON. This avoids pickle,
executable payloads, and opaque binary model objects.

## Concurrency

A caller may save unconditionally, or supply expected_revision. The latter is an
optimistic concurrency check. A stale writer receives CognitiveStateConflict
instead of silently overwriting a newer snapshot.

The initial snapshot should be written unconditionally. Subsequent writes should
use the revision returned from the previous save or load.

## API

- save_world_model_state(connection, agent_id, model)
- load_world_model_state(connection, agent_id)
- save_intrinsic_motivation_state(connection, agent_id, state)
- load_intrinsic_motivation_state(connection, agent_id)

The load helpers return the reconstructed object and its current revision. The
caller remains responsible for saving at appropriate checkpoints and for handling
revision conflicts.

## Live brain-server integration

`brain.cognitive_runtime.CognitiveRuntime` loads one runtime per agent and updates
it from received observations and attempted-action transitions. The brain server
keeps these objects synchronized across request handlers.

Motivation state is saved on the first observation and then batched across 16
observations. World-model snapshots are saved on the first eligible transition,
then batched across 16 attempted transitions, with death-triggered saves. Dirty
state is also flushed at completed transition boundaries, body-connection
disconnects, and server shutdown. These boundaries limit routine serialization
while reducing loss of recent in-memory updates after normal restarts.

The runtime persists only the predictor and intrinsic-motivation snapshots. It
does not persist PPO checkpoint weights or optimizer state and does not save every
observation. Raw observations and transitions remain in the existing experience
tables.

Use a copied or isolated database for initial integration testing. The research
branch still needs full Python/Node execution and live-Minecraft validation before
this integration should be ported into the user's newer local v11 checkout.
