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

## Current limits

This module is not automatically called by the brain server. It does not yet
persist PPO checkpoint weights or optimizer state, and it does not save every
observation. The state store is a compact snapshot layer that a later server
integration can call at safe transition/rollout boundaries.

Use a copied or isolated database for initial integration testing.
