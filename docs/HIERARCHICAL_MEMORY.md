# MINEBRAIN Hierarchical Memory

## Design goal

MINEBRAIN should retain useful understanding without keeping every past observation active. This design borrows principles from biological memory systems, but uses compact software representations rather than claiming to reproduce a human brain.

The body adapter reports what is observable. The memory subsystem stores and retrieves experience. The neural policy remains responsible for choosing actions. Memory signals do not issue commands or contain a developer-authored list such as "zombie means flee."

## Memory layers

### Working memory

A bounded, in-process window of the most recent 16 observations. It tracks entity types currently being encountered and short-term outcome history. It is discarded on restart because persistent layers hold lasting information.

### Episodic memory

The existing records table remains the detailed event and observation history. Important episodes are stored as small references to an existing record, not copies of its observation JSON. The reference table is capped at 512 entries per agent and keeps the most salient entries.

An episode becomes salient through novelty, surprising outcomes, large reward magnitude, or a verified terminal death. This curation affects the compact index only. It does not delete underlying records. Each retained episode is also linked to the entity types visible in its originating observation, allowing later retrieval by association rather than a full history scan.

### Semantic memory

The entity_associations table stores compact counts for each observed registry entity ID: number of policy transitions in which it appeared, number associated with harm, accumulated health loss, and deaths. A neutral Beta prior represents uncertainty before evidence exists.

These are co-occurrence associations, not proof that a particular entity caused damage. Damage could also come from a fall, lava, or another source. Multiple nearby entity types can share credit in this initial version; this limitation is explicit and should be improved with better causal attribution.

### Procedural memory

The neural policy weights and optimizer checkpoint represent learned action behavior. They remain separate from the SQLite experience database.

## From memory to the policy

The cognitive memory module retrieves associations only for entity types in the current observation. It appends ten normalized summary features to the policy input:

1. Highest learned memory salience among visible entity types.
2. Highest learned harmful-outcome probability.
3. Mean harmful-outcome probability.
4. Highest confidence in an entity association.
5. Fraction of visible entity types not encountered before.
6. Mean observed health loss per exposure, normalized.
7. Recent harmful-outcome rate in the working window.
8. Recurrence of currently visible entity types in working memory.
9. Highest salience among recalled episodes linked to currently visible entities.
10. Mean recurrence of entity-linked episodic memories for the visible entity types.

It also appends four features for each of the nearest eight visible entities: that entity type's learned harmful-outcome probability, confidence, highest recalled-episode salience, and recalled-episode frequency. These are aligned with the same nearest-entity slots used by the ordinary observation encoder. This lets the neural policy distinguish the learned history of one visible entity type from another instead of receiving only a blended risk score.

The policy can also receive episode counts, salience, and surprise for each visible entity in the compact memory context. It can learn whether these signals matter and how they interact with health, hunger, equipment, movement, and the rest of its observation. The memory layer does not select fight, flee, eat, or explore.

Unknown entities begin uncertain. Novelty can make them salient to memory, but does not automatically make them dangerous. Repeated harmless co-occurrence reduces the estimated harm rate; repeated harmful co-occurrence strengthens the association.

## Consolidation and storage efficiency

- Detailed observations are stored once in records.
- Important episode entries contain only a reference, score, surprise value, and reason code.
- Semantic associations aggregate repeated experiences into a few numeric counters.
- Working memory is bounded and never written as repeated full JSON.
- Historical PPO transitions are not replayed into PPO after restart. PPO rollouts are on-policy; reusing stale samples would be incorrect. Memory consolidation can use historical records for analysis without pretending those samples are fresh PPO data.

This gives MINEBRAIN a compact long-term summary while preserving original evidence for inspection.

## Checkpoint compatibility

The expanded memory input creates observation schema 6 and model version 6. Existing v5 model weights are migrated automatically: old input weights are copied unchanged and all 42 new input columns are initialized to zero. This preserves the old policy's initial behavior while allowing PPO to learn how to use memory. Old optimizer moments are not reused because their first-layer tensor shape is incompatible. Original v5 checkpoint files are left untouched.

## Agency boundary: survival fallback

The body adapter's legacy automatic-eating supervisor is disabled by default. Hunger and food availability remain part of the observation, so the neural policy can select the `eat_food` action itself. To run a controlled comparison with the old automatic fallback, explicitly set `MINEBRAIN_SURVIVAL_FALLBACK=true`. Immediate movement safety overrides remain a separate last-resort layer; they do not assign general-purpose priorities.

## Limitations and validation

- Association learning is currently limited to observed entity registry IDs and health-loss/death outcomes.
- It cannot yet distinguish which of several nearby entities caused damage.
- It does not yet learn block, item, dimension, or multi-step causal concepts.
- It supplies memory features to the existing policy, but does not guarantee the policy will use them effectively until trained and evaluated.
- Live Minecraft validation is required to measure whether added memory improves survival, exploration, and generalization.
