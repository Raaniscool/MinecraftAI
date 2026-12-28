# Major-Update Memory Maintenance Command

## Purpose

The maintenance command provides one entry point for the episodic and semantic
memory tools added on this research branch.

It does not start Minecraft, the brain server, training, or action selection.

## Preview is the default

From the repository root:

```powershell
python -m memory.major_update --db data/minebrain_memory.sqlite3 --agent-id minebrain-001
```

The default opens SQLite in read-only mode and reports:
- integrity and foreign-key status,
- the important episodes selected for possible consolidation,
- score and source record/run identifiers,
- likely semantic concept pairs,
- how many episodes and pairs would be processed.

It does not create tables or write rows.

## Explicit apply

First use a copied or isolated experiment database. After verifying that database
and its backup, explicitly apply:

```powershell
python -m memory.major_update --db experiments/your-session/minebrain_memory.sqlite3 --agent-id minebrain-001 --apply
```

Apply adds or updates only:
- episode_consolidation_links,
- consolidated_memory_clusters,
- semantic_episode_pairs,
- semantic_associations.

It never deletes raw records, transitions, or important-episode references. It does
not change PRAGMA user_version or any checkpoint. The report checks raw record and
transition counts before and after and reports foreign-key integrity.

## Predictive evaluation

The read-only evaluator can be included in either mode:

```powershell
python -m memory.major_update --db data/minebrain_memory.sqlite3 --agent-id minebrain-001 --evaluate-world-model
```

This evaluates prediction quality, not survival or policy skill. It does not change
the database or checkpoints.

## Limits

- The command is explicit maintenance, not automatic server integration.
- Use the correct agent ID from the database.
- The research branch is based on an older GitHub snapshot, not the user's newer
  local v11 checkout.
- GitHub Actions has not been able to allocate a runner for the draft PR, so run
  the focused test modules and full project regression in a working environment
  before merging or applying to a live database.


## Live cognitive runtime side channel

When `brain.server` receives an observation, it loads/reuses the agent's
`CognitiveRuntime`, updates and persists bounded motivation signals, and includes
those signals in the response. After a selected policy action receives matching
body execution telemetry, the empirical world model records the subsequent observed
outcome and persists its updated snapshot.

This is diagnostic/predictive infrastructure only. It does not choose actions,
change reward, override the policy, or alter PPO checkpoint dimensions. Use an
isolated database first and run the full regression suite before live testing.


## Execution evidence for predictive evaluation

The offline evaluator only trains and scores on transitions whose action has a
matching attempt event for the same run, observation sequence, and action name.
New `neural_action_outcome` and `action_applied` events carry an explicit
`attempted` field. A failed task with `attempted: true` remains an observed
outcome and is included; an action with `attempted: false`, a recorded
override, or missing/mismatched evidence is excluded. The separate `success`
field describes the outcome, not whether the policy issued the action. Older
logs without the attempted flag are treated conservatively: only legacy positive
success events are accepted.


## Exploration-reward ablation

The default discovery bonus rewards entry into a previously unseen 4x4 horizontal
cell. For a matched experiment that tests whether exploration is maintained without
that hand-designed bonus, start the research-branch brain server with:

```powershell
python -m brain.server --discovery-reward 0
```

This disables only the fixed discovery bonus. Observed health/hunger changes and
terminal outcomes continue to provide reward feedback. The default is unchanged;
compare multiple matched seeds/worlds before changing the default or claiming that
intrinsic motivation has replaced reward shaping.

## Behavioral autonomy audit

See [BEHAVIORAL_AUTONOMY_AUDIT.md](BEHAVIORAL_AUTONOMY_AUDIT.md) for the source-path
review, changes to hard-coded capability filters, and the distinction between
policy-selected goals, manual user commands, and low-level validity checks.


## Separating action attempts from task outcomes

The live body emits a `neural_action_attempted` event immediately when a policy
action is dispatched, before waiting for an asynchronous result. The later
`neural_action_outcome` event records task success or failure separately. This
preserves the fact that an action was issued even if an override or disconnect
interrupts it. Failed-but-attempted actions followed by a normal next observation
remain eligible for predictive learning. Controller-interrupted actions are
censored from predictive learning until the body can provide an interruption-time
state snapshot; their PPO rollout is excluded. Actions rejected before dispatch
are not counted as attempted.


## Bounded cognitive-memory recall

Consolidated and transferred cluster retrieval uses a bounded candidate scan
(default maximum 2,048 rows per subsystem per observation). Candidates are sorted
by support and recency before contextual similarity ranking. Each returned item
includes `candidate_scan_capped`, which is true when the configured candidate
limit was reached. The optional `candidate_limit` argument can lower or raise
the cap (up to 10,000) for controlled diagnostics.


## Port-ready cognitive policy feature adapter

`brain.cognitive_features.encode_cognitive_features` creates a fixed 261-value
normalized feature vector from motivation signals and world-model predictions for
all 23 policy actions. `append_cognitive_features` preserves the base prefix and
rejects incorrect widths, schema versions, or fingerprints. The adapter is not
yet connected to PPO. Porting to the newer local v11 checkout requires increasing
the observation width by 261, preserving all existing input-weight columns,
zero-initializing the new tail, bumping schema/checkpoint versions, and testing
migration on disposable copies. See `COGNITIVE_FEATURE_SCHEMA.md`.


Cognitive snapshots are also flushed when a body connection closes, in addition
to transition boundaries and clean server shutdown. This protects the latest
batched memory state when the body process is restarted while the brain server
remains running.


## Interrupted body connections

If a body process loses its TCP connection without sending `run_ended`, the
server treats any still-pending action as censored. It closes the PPO trajectory
boundary, flushes a valid batch or discards an undersized remainder, persists an
interrupted run-end event, and flushes per-agent cognitive snapshots. This keeps
GAE and database run status from silently leaking across body restarts.
