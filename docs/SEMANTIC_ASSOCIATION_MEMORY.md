# Semantic Co-Occurrence Memory

## Purpose

The current entity memory records selected entity-to-outcome statistics. This
module adds a broader semantic-association layer by extracting concept identifiers
from salient episode observations and counting which concepts appeared together.

Example concepts:
- entity:zombie
- item:iron_ingot
- block:minecraft:grass_block
- biome:plains
- dimension:overworld

Names are preferred over numeric registry IDs when possible so associations are
more portable across servers and Minecraft versions. Numeric registry IDs remain a
fallback only when an entity has no usable name.

## Learning process

1. Read the agent's important-episode references.
2. Decode each source observation, supporting plain JSON and zlib-json-v1 payloads.
3. Extract up to 24 stable concept identifiers from environment, nearby entities,
   inventory, interactable blocks, resource candidates, crafting outputs, and
   curiosity-discovered block/entity/item types.
4. Build unordered concept pairs for that episode.
5. Store one idempotent source link for each pair/episode combination.
6. Recompute support, distinct run count, and distinct context count for affected
   pairs.
7. Label patterns as either co_occurrence_only or repeated_observed_association.

A repeated association requires at least five episode supports, three distinct
runs, and two distinct contexts. These thresholds are conservative defaults, not a
claim that the relationship is causal or universally true.

Context diversity is measured using dimension, biome when available, and the
block below the agent. Coordinates are deliberately not part of the context key,
so repeated discoveries in different areas can reinforce a general association.

## Provenance and limits

Each pair link points to a specific important episode, run, observation sequence,
and context key. Raw observations remain unchanged. Re-running the miner is
idempotent and does not inflate support.

All associations are explicitly non-causal. For example, observing a zombie and a
loss of health in the same episode does not prove that the zombie caused the loss.
This module only stores that two concepts were observed together.

The miner does not:
- choose actions,
- add reward,
- label entities as threats,
- create action rules,
- train PPO directly,
- delete source observations,
- treat player entities as mob concepts.

## API

- extract_concept_nodes(observation)
- mine_semantic_associations(connection, agent_id)
- recall_semantic_associations(connection, agent_id, observation)

Mining is explicit and adds the tables semantic_episode_pairs and
semantic_associations without changing PRAGMA user_version. Retrieval returns
matched concepts, related concepts, support counts, run/context diversity, and an
evidence label.

## Integration status

The module is not yet automatically called by CognitiveMemory or the brain server.
A later reviewed integration can use retrieved associations as informational
features for PPO, with a checkpoint migration and controlled ablation. Until then,
this is a standalone semantic-memory subsystem.
