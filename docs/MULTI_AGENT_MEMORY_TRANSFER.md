# Multi-Agent Memory Transfer

## Goal

Allow independently identified MINEBRAIN agents to share selected experience summaries
without mixing their identities, raw records, model weights, or PPO rollouts.

## Transfer format

New exports use transfer format v2 and contain:
- source agent ID and format version,
- exported timestamp and SHA-256 digest,
- compact context-cluster summaries,
- stable entity names and legacy numeric entity registry IDs,
- episode support count and mean observed outcomes,
- visible entity support counts,
- a short list of representative source memory IDs,
- semantic concept-pair associations with episode/run/context support,
- evidence labels and explicit causal_claim_allowed=false.

It does not contain raw observation payloads, world saves, authentication tokens,
model checkpoints, or optimizer state.

## Explicit workflow

1. Consolidate episodes for the source agent.
2. Export selected clusters with export_memory_bundle.
3. Move the JSON bundle through the chosen trusted channel.
4. Import it into a different target agent with import_memory_bundle.
5. Recall context-matched imported knowledge with retrieve_transferred_memories.

Imports require an existing target agent identity. Self-transfer is rejected.
Bundles are capped at 256 clusters and 1 MiB. The importer continues to accept
legacy v1 bundles that contain only numeric entity IDs; those memories use the
registry-ID recall fallback. V1 bundles containing v2-only name fields are rejected
rather than silently interpreting an unknown schema. A SHA-256 integrity digest
is checked before any imported row is written. This digest detects changes to the bundle, but
it is **not an author signature** and does not prove that the claimed source agent
created it. Source identity is self-asserted in the bundle. Only import bundles
received through a trusted channel or otherwise authenticated out of band.

## Provenance and separation

Imported summaries are stored in transferred_memory_clusters, separate from
consolidated_memory_clusters and entity_associations. The target agent's own
experience counters are never incremented by an imported observation.

The source agent ID and source cluster key remain attached to every imported row.
Re-importing the same bundle is idempotent. A later bundle from the same source can
refresh the same cluster when its episode support is equal or greater; a bundle
with reduced support is ignored.

Cluster recall prefers stable entity names when both source and target have them,
so registry-ID changes across Minecraft versions or modpacks do not break entity
matching. V1 bundles and observations without names fall back to numeric IDs.

Imported knowledge is a candidate source of context, not ground truth. Its outcomes
remain observational, and causal_claim_allowed is always false. The transfer system
does not copy a source agent's policy, imitate its actions, add reward, or select
actions.

## Current limits

- This is summary-level knowledge transfer, not behavior cloning.
- Numeric entity registry IDs are only meaningful when the agents use compatible
  Minecraft versions/registries; stable names are preferred when both sides supply
  them.
- Context matching currently uses dimension, biome, and visible entity-type overlap.
- There is no trust/reputation system for source agents yet.
- The receiver must explicitly call context-summary or semantic-association retrieval
  and decide how to expose the imported feature to learning. The brain server and
  PPO encoder are not changed by this module.

## Verification

The tests cover export validation, digest corruption, version mismatch, self-import
rejection, source provenance, separation from native memory, context matching,
idempotent imports, support-increasing refreshes, causal-claim rejection, and
additive SQLite schema creation.
