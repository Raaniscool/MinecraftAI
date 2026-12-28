# Episodic Memory Consolidation v2

## Purpose

MINEBRAIN already records complete observations and transitions, while the important-episode table acts as a small index of salient experiences. This module adds a second layer: compact, context-grouped summaries that can be retained and recalled without repeatedly scanning every raw observation.

This is a memory organization and retrieval capability. It is not a new action controller, does not tell the policy what to do, and does not claim that nearby entities caused an outcome.

## Data flow

1. Read important-episode references for one agent.
2. Join each reference to its original observation record and optional transition.
3. Read any entity links attached to that episode.
4. Compute a score from salience, surprise, reward magnitude, health/hunger impact, novelty, recurrence, and age.
5. Select a context-diverse batch so one repeated situation cannot consume the whole batch.
6. Write a compact episode reference and update a summary cluster.
7. Recall clusters using stable entity-name overlap when available, falling back
   to numeric registry IDs for older observations, plus dimension and biome.

The source record and transition remain unchanged. The new tables link to the source observation using the existing agent/run/sequence key. The compact summary records its evidence basis and explicitly stores causal_claim_allowed=false.

## Scoring signals

| Signal | Purpose |
|---|---|
| Salience | Retains the existing episode importance judgment |
| Surprise | Gives priority to outcomes that differed from the current association estimate |
| Reward magnitude | Preserves large positive and negative experiences |
| Health impact | Preserves meaningful health changes |
| Hunger impact | Preserves meaningful hunger changes |
| Novelty | Prioritizes episodes tagged as new entity associations |
| Recurrence | Gives some weight to patterns represented across multiple episodes |
| Age | Applies a 30-day half-life with a 0.25 floor |

Both positive and negative reward magnitude can raise importance. An old episode loses ranking priority gradually, but age alone never reduces its score to zero. Death contributes a small additional preservation signal.

The weights are versioned in code and should be evaluated against held-out retrieval tasks before tuning. They are not claims about the ideal way biological memory works.

## Run it safely

The command is read-only unless --apply is provided.

Preview:

```powershell
python -m memory.consolidation --db data/minebrain_memory.sqlite3 --agent-id minebrain-001
```

Explicitly write compact summaries:

```powershell
python -m memory.consolidation --db data/minebrain_memory.sqlite3 --agent-id minebrain-001 --apply
```

Use the actual agent ID from the database. Start with a database copy or isolated experiment database, not the only live database.

## Storage

The additive tables are:

- episode_consolidation_links: one idempotent link for each summarized source episode.
- consolidated_memory_clusters: aggregated support and outcome statistics for similar contexts.

The extension does not increment PRAGMA user_version because it is an independently initialized additive subsystem. The table structure has its own CONSOLIDATION_VERSION. Existing SQLite schema and existing records are not rewritten.

A source episode link is unique by agent, run, and sequence. Re-running consolidation skips previously linked episodes, so it cannot double-count them. Original observations and transitions are not deleted.

## Retrieval

retrieve_consolidated_memories compares the current observation to stored context clusters. It returns support counts, mean observed reward, mean health/hunger loss, death fraction, entity support, and representative episode IDs.

Retrieval is informational. The caller can expose these values to a future policy-input experiment, but this module never selects actions or issues commands.

## Evidence limitations

- Entity/outcome associations remain observational. Multiple nearby entities, terrain, and unseen factors can contribute to the same outcome.
- A matching context is not necessarily the same causal situation.
- Mean rewards are conditioned on the recorded policy and environment history. They must not be interpreted as causal action effects.
- The current context key uses coarse region, biome, dimension, block-below, and visible entity types. It does not yet encode a full spatial map.
- This module is not yet called automatically by the brain server or included in PPO input. Integration requires a separate reviewed change and checkpoint compatibility tests.

## Tests

The focused test module covers schema additivity, read-only preview, context diversity, preservation of positive/negative/death experiences, age decay, idempotent writes, retrieval relevance, compressed payload compatibility, and foreign-key integrity.


## Stable entity identity across versions

Each new context summary includes normalized entity names from the observation
(e.g. `zombie`) alongside the original numeric registry IDs. Recall prefers
matching stable names when both the stored and current context contain names.
Older records that lack names continue to use the numeric-ID fallback. These
labels improve cross-version matching but remain descriptive identity hints, not
causal evidence.


## Summary format v2

New compact episode summaries include normalized stable entity names alongside
the numeric registry IDs in their context and evidence. This is a summary-format
version change; the original source observations and transitions remain unchanged.
Legacy stored cluster contexts without names remain readable through the numeric-ID
fallback during recall.


Each consolidation evidence record now also stores its `summary_version`. Version 2
records include normalized stable entity names in addition to numeric registry IDs,
so later audits can tell which context representation was used. Earlier stored
context JSON without names remains valid and is recalled through the legacy
registry-ID fallback.
