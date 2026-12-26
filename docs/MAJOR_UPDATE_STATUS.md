# MINEBRAIN Major Update: Current Engineering Status

This document separates completed local work reported by the user from the new
research components added on this GitHub branch. The GitHub branch was based on an
older v10 feature-branch snapshot; it is deliberately not represented as the user's
newer local v11 checkout.

## Existing local work reported by the user

The user's local checkout has already completed:
- database payload compression with verified backups and integrity checks,
- stable entity identity and bounded working memory,
- evidence labels separating co-occurrence from causation,
- procedural action-context outcome aggregates,
- 184 procedural-policy input features,
- v10-to-v11 checkpoint migration preserving existing weights,
- 187 passing local Python and Node tests,
- isolated learning-session preparation with database and checkpoint verification.

Those changes are not all present in this GitHub base branch and must not be overwritten
by it.

## New research work on this branch

### Episodic consolidation
- Scores important episodes using salience, surprise, observed reward magnitude,
  health/hunger impact, novelty, recurrence, and age.
- Uses a non-zero age-decay floor.
- Preserves links to original records and transitions.
- Creates context-diverse compact clusters.
- Supports context-similarity recall.
- Has a read-only preview and explicit apply operation.
- Never deletes raw records.

### Semantic co-occurrence memory
- Extracts named concepts from environment, nearby entities, inventory,
  interactable/resource candidates, crafting outputs, and curiosity observations.
- Counts pair co-occurrence across episodes, runs, and distinct contexts.
- Requires support in multiple runs and contexts before labeling a pattern as a
  repeated observed association.
- Stores source episode links and never infers causation.

### Empirical world-model baseline
- Predicts one-step reward, health/hunger deltas, movement distance, and explicitly
  observed death frequency.
- Uses action/context, action-wide, and global support with backoff.
- Reports uncertainty and support.
- Rejects samples by default unless the caller explicitly confirms the policy action
  actually executed.
- Supports versioned JSON snapshots.

### Intrinsic motivation state
- Tracks health and hunger need signals, context novelty, prediction error, and
  learning progress.
- Bounded, serializable state.
- Signals do not select actions or add reward automatically.

### Persistent cognitive snapshots
- Stores compact predictor/motivation state per agent and subsystem.
- Uses schema-version validation, 4 MiB size limit, and optimistic revision checks.
- Adds a separate SQLite table and does not bump PRAGMA user_version.

### Cross-agent memory transfer
- Exports compact context clusters and semantic concept associations.
- Uses a SHA-256 integrity digest and strict bundle validation.
- Imports summaries into tables separate from the target agent's own memories.
- Keeps source-agent provenance, is idempotent, and permits support-increasing
  refreshes.
- Does not transfer raw records, checkpoints, optimizer state, or world saves.

### Unified maintenance command
- `python -m memory.major_update` provides one entry point for episodic and semantic maintenance.
- Default mode is read-only and previews selected episodes and candidate semantic associations.
- `--apply` explicitly writes only additive episodic and semantic summaries.
- Optional `--evaluate-world-model` includes read-only chronological predictor evaluation.
- Reports database integrity, foreign-key checks, write scope, and before/after raw record and transition counts.

### Offline predictive evaluation
- Opens SQLite in read-only mode.
- Supports both plain and compressed observation payloads.
- Excludes transitions with recorded safety/control/action override events.
- Uses chronological whole-run holdout when multiple runs exist.
- Uses prequential prediction on the held-out stream.
- Compares context-aware forecasts with a global-only baseline.
- Reports coverage and MAE/Brier metrics, not survival or policy skill.

## Not yet integrated

These components are standalone modules on this research branch. They are not yet
automatically invoked by CognitiveMemory or the brain server. The new world-model
and motivation state are not currently used as PPO inputs or rewards. Semantic and
transferred-memory retrieval are not yet exposed to the live policy. No checkpoint
dimensions are changed by this branch.

Integration into the user's newer local v11 checkout requires a deliberate merge
and interface review, followed by:
1. additive database migration tests on a verified copy,
2. server lifecycle and persistence hooks,
3. explicit policy-input schema changes where justified,
4. checkpoint migration preserving existing weights,
5. ablation tests that isolate each new signal,
6. full Python/Node regression,
7. controlled live-Minecraft evaluation.

## Remaining major intelligence goals

- A richer world model that predicts blocks, inventory, entity motion, and longer
  sequences, with uncertainty and calibration.
- Longer-horizon planning and prediction-error-driven model refinement.
- More complete selective episodic consolidation and semantic concept learning.
- Intrinsic motivation tested as a learned signal rather than a hard-coded action
  rule.
- Demonstrations and experience transfer from other agents, evaluated by outcomes.
- Full inventory, crafting, storage, furnace, workstation, and environment
  interaction coverage.
- Controlled baseline-versus-trained survival, exploration, crafting, and task
  evaluations across multiple seeds and worlds.
- Evidence of generalization across different servers and environments.

## Validation status

The user's local v11 branch has a reported 187-test pass. That result does not test
the new research branch.

GitHub Actions jobs for this draft PR repeatedly failed before a runner was assigned
(the jobs reported runner_id=0 and no steps). No passing CI result has therefore
been established for the new code in this environment. Treat all newly added code
as requiring a real test run before merging or live integration.

## Engineering rules

- No memory/prediction subsystem directly overrides policy actions.
- No co-occurrence or observational prediction is called causal.
- No raw experience is deleted during early consolidation work.
- No training against the only copy of a database or checkpoint.
- No claim of improved survival or intelligence without a controlled evaluation.
