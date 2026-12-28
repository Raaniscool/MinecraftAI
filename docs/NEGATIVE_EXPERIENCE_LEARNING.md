# Negative Experience Learning (NEL)

## Goal

NEL adds a persistent, experience-driven layer for learning which observed contexts tend to precede negative outcomes. It does not ship with a hard-coded list of dangerous mobs, blocks, biomes, or items. A cue starts uncertain and its estimate changes as MINEBRAIN accumulates both negative and non-negative observations.

## Evidence currently used

The first implementation extracts bounded context cues from the observation that preceded a verified transition:

- The block directly beneath the agent.
- Dimension, biome, weather, and day/night state when those fields are available.
- Low-health and low-hunger state descriptors.
- Food availability, armor coverage, equipped item names, and equipment wear state when present in the inventory snapshot.
- A nearby entity type only when exactly one distinct non-player entity type is visible and the policy action was actually dispatched.

The body currently supplies block-below, dimension, weather, and day/night fields. Biome is supported by the memory reader when supplied, but is not currently emitted by the body observation.

Damage, an explicit death event, or a negative low-health/low-hunger state reward component records a negative outcome. Death remains a distinct, stronger signal and is also retained as a high-salience episodic reference. Respawning does not clear the learned association table or death episode.

## How an association changes

Each cue stores its exposure count, negative-outcome count, observed health loss, and death count. A neutral Beta prior keeps new cues uncertain. The displayed negative-outcome estimate is combined with a support-confidence factor, so a single observation does not immediately produce a strong risk score.

Non-negative exposures count too. Repeated observations without a negative outcome can lower a cue's estimated risk. This makes the association revisable rather than a permanent BAD label.

The resulting context-risk summary is folded into the existing fixed-size memory features already appended to the PPO observation. No policy input width or checkpoint tensor shape is changed. The response cognition diagnostics also expose the currently observed NEL concepts, their support, estimated risk, and evidence basis.

## Attribution limits

These statistics are observational associations, not proof of cause. MINEBRAIN may be standing on a particular block while taking damage from a different source. For that reason, the diagnostics explicitly set `causal_claim_allowed=false`.

When multiple distinct mob types are visible, NEL does not mark every mob harmful. An entity-specific harm update and episodic link are made only when one distinct entity type is present and the policy action was dispatched. Environmental and state context can still be recorded for a real observed outcome such as a death, even when a policy action was not dispatched; this does not assign blame to an unattempted action or to a nearby mob.

## Scope and next validation

This is an initial context-association stage. It learns from the context immediately before a verified outcome. It does not yet solve long-delay credit assignment, identify the true physical cause of damage, or guarantee improved survival. Longer-term work should add richer context history, temporal credit assignment, controlled evaluation, and tests that compare survival and recovery behavior against a baseline.

Before this branch is used in a live Minecraft session, run the complete Python and JavaScript suites locally or through a functioning CI runner, then evaluate repeated survival scenarios with isolated databases and checkpoints. The current test setup should remain separate from the active MINEBRAIN test checkout until that validation is complete.
