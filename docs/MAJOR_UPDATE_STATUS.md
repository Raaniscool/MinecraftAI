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
- Learns only from attempted actions with a trustworthy, uncensored next outcome;
  cleanly completed failed actions remain useful negative experience. Pre-dispatch
  rejections and post-dispatch interruptions are excluded from predictive learning
  because no state snapshot is captured at the interruption point.
- Supports versioned JSON snapshots.
- Context identity prefers stable entity names and falls back to legacy numeric
  registry identifiers, preserving recall from older snapshots.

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
- Includes stable entity names alongside numeric registry IDs for cross-version recall.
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
- Requires a matching immediate `neural_action_attempted` event, or compatible
  legacy attempt evidence, for the same run, observation sequence, and action name.
- Treats task success separately from execution: a failed but attempted action
  remains a valid observed outcome for learning.
- Excludes recorded overrides, explicit not-attempted events, and transitions
  without matching attempt evidence.
- Reads compressed or plain event and observation payloads.
- Uses chronological whole-run holdout when multiple runs exist.
- Uses prequential prediction on the held-out stream.
- Compares context-aware forecasts with a global-only baseline.
- Reports coverage and MAE/Brier metrics, not survival or policy skill.

## Brain-server lifecycle integration on this research branch

The research branch now connects the empirical world model and intrinsic motivation
state to the brain-server lifecycle through `brain.cognitive_runtime.CognitiveRuntime`.

- A runtime is loaded once per agent by `BrainServer`, then reused across runs and
  connections handled by that server, with per-agent synchronization for concurrent
  request handlers.
- Versioned predictor and motivation snapshots are loaded from SQLite and saved
  with optimistic revision checks.
- Motivation snapshots are batched across 16 observations; world-model snapshots
  are batched across 16 attempted transitions. Dirty state flushes at completed
  transition boundaries, body disconnects, and server shutdown.
- Every received observation updates bounded need and context-novelty signals.
- The server returns motivation diagnostics, a prediction for the selected action,
  and bounded consolidated/semantic/transferred-memory recall in an additive
  `cognition` response field. These remain diagnostic side-channel data.
- Completed transitions update the world model when an immediate
  `neural_action_attempted` event matches the pending action and observation.
- The attempt marker is emitted before asynchronous work completes, so death or
  disconnect during an action does not erase evidence that it was issued.
- Never-issued, rejected, mismatched, or controller-interrupted actions are
  excluded from predictive learning. Failed-but-attempted actions remain useful
  when followed by a normal, uncensored next observation.
- Death frequency is updated only when an explicit death event is observed.
- The predictor and motivation state do not select actions, change reward, override
  the policy, or add PPO inputs. Existing checkpoint dimensions are unchanged.

This is a side-channel integration, not evidence that PPO has learned to use these
signals. Consolidated, semantic, and transferred memories are exposed to the response
for inspection, but they are not PPO inputs and do not choose actions.

## Policy autonomy and hard-coded behavior audit

See [BEHAVIORAL_AUTONOMY_AUDIT.md](BEHAVIORAL_AUTONOMY_AUDIT.md). The current source
review found that resource/crafting automatic choosers are reserved for explicit
user-command paths; the neural-policy paths require a supplied selected candidate.
Navigation requires an explicit destination, and curiosity records questions and
evidence without choosing movement goals.

Changes include replacing the hard-coded food-name set with registry food metadata,
removing the positive crafting-output whitelist in favor of live recipe discovery
with rotating candidate windows, and requiring explicit source/action/sequence
identity in execution telemetry. Low-level affordance validation and manual user
commands remain intentionally available.

The fixed exploration bonus can now be ablated with
`python -m brain.server --discovery-reward 0`; default reward behavior remains
unchanged pending matched experiments.

The research branch remains based on an older feature-branch snapshot, not the
user's newer local v11 checkout. Porting this integration to local v11 still requires
a deliberate interface review, then:
1. additive database migration tests on a verified copy,
2. lifecycle integration tests and full Python/Node regression,
3. optional policy-input experiments with checkpoint migration preserving weights,
4. ablation tests that isolate each new signal,
5. controlled live-Minecraft evaluation.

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


Live memory retrieval now caps consolidated and transferred cluster candidate scans
at 2,048 by default and reports when that candidate cap is reached.

## Fixed cognitive feature adapter

A port-ready fixed-schema encoder now lives in `brain/cognitive_features.py`.
Schema v2 produces 261 normalized features: motivation signals with known-value
masks plus empirical outcome predictions for all 23 policy actions, including
`attack_entity`. The schema has a version and SHA-256 fingerprint, and
`append_cognitive_features` validates the base width and exact schema identity
before concatenation. It does not select actions, change rewards, mutate the
cognitive models, or change the research branch's PPO/checkpoint dimensions.
See `docs/COGNITIVE_FEATURE_SCHEMA.md` for the exact order and the required v11
checkpoint migration steps.


## Terminal transitions without a next observation

An explicit death event may close a pending transition as an observed terminal
outcome. The cognitive runtime receives an empty next-state object rather than the
previous observation repeated, so it can learn the terminal reward and death
evidence without inventing zero health, hunger, or movement deltas.

A normal `run_ended` event is different: the last pending action has no observed
result. Its decision and event records remain stored, but no PPO transition or
world-model sample is created from that censored action.


## Bug-audit corrections on the research branch

The subsequent review added regression coverage and corrected several edge cases:

- Context prediction now falls back to a sufficiently supported legacy registry-ID bucket when the newer stable-name bucket is still sparse. The stable-name builder also consistently falls back to `entity_name` when `name` is the literal `unknown`.
- Only confirmed dispatched actions enter PPO. A terminal death before dispatch is retained as an environmental/death record but is not trained as though the selected policy action had executed.
- A normal `run_ended` event with a pending action is censored rather than converted into a fabricated zero-reward outcome.
- Controller-interrupted actions remain recorded as attempts, but their predictive outcome is censored when no state snapshot exists at the interruption point.
- Abrupt body disconnects now close GAE at the run boundary, flush a valid PPO batch, discard undersized leftovers, and write an explicit interrupted run-end event when the database still marks the run active.
- The offline evaluator accepts compressed-only observation rows where the plain JSON column is null, and its legacy `action_applied` evidence rule matches the brain server.
- Look-direction actions are applied only after movement authority has been granted.

These changes have focused regression tests, but none has been confirmed by a completed CI run or local execution in this environment.
