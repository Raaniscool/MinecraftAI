# Negative Experience Learning (NEL)

## Goal

NEL gives MINEBRAIN persistent, experience-driven memory for negative outcomes. Death is an explicit, strongly negative terminal event. The PPO reward already applies a terminal death penalty; NEL additionally stores a durable death marker and links the death outcome to context cues observed immediately before it.

It does not ship with a hard-coded list of dangerous mobs, blocks, biomes, food, or effects. A cue begins uncertain. Its estimate changes only as MINEBRAIN observes damage, death, and non-negative exposure.

## Evidence used

Context cues include:

- The block directly beneath the agent.
- Dimension, biome, weather, and day/night state when those fields are available.
- Low-health and low-hunger states.
- Food availability, armor coverage, equipped item names, and equipment wear state.
- Active status effects, including their registry name when available.
- Nearby non-player entity types as ordinary exposure counts.
- A mob receives a negative update only when Mineflayer explicitly reports it as a recent damage source. Nearby presence alone is never treated as evidence of harm.

The body supplies active status-effect ID, name, amplifier, and remaining duration from Mineflayer's entity state. Effect-applied and effect-ended events are recorded. The body also records Mineflayer's `entityHurt(entity, source)` event for MINEBRAIN and carries recent non-player source identity and its event timestamp into the next observations. Repeated one-second snapshots of the same hit are deduplicated for ordinary learning updates; an explicit death may still reuse that recent hit as separate terminal evidence. Effects and entities are not pre-labelled as good or bad. For example, a Hunger effect becomes a negative cue only when observed outcomes provide evidence for that association.

## Death and temporal credit

The working memory keeps a bounded window of the latest eight policy observations. When an explicit death event arrives, NEL reinforces:

1. Cues present in the final observation before death.
2. Non-entity cues that appeared in at least two observations in that short window.

Each selected cue receives one update for that death, not one update per repeated frame. This helps retain conditions that persisted or worsened before death while avoiding automatic blame for a one-off earlier cue. The dedicated `outcome:death` record persists the explicit death count, and the episode is stored with high salience.

Death attribution is deliberately conservative. Nearby mobs are not added to the temporal cue window. Nearby mob sightings count as exposure, which lets repeated non-harmful exposure revise an old estimate. A mob receives a negative update only when an explicit recent damage-source event identifies it. If the source is not available, MINEBRAIN learns from environmental, state, and status-effect cues instead of guessing which mob caused the outcome.

## How associations change

Each cue stores its exposure count, negative-outcome count, observed health loss, death count, and last-seen time. A neutral Beta prior keeps new cues uncertain. Support confidence prevents one event from creating a strong risk estimate.

Non-negative exposures count too. Repeated exposure without a negative outcome can lower the estimated risk. This keeps associations revisable rather than permanent BAD labels.

The existing fixed-size memory feature vector and PPO input shape are unchanged. Death is reinforced through the existing terminal reward, persistent episode memory, and learned context associations. Cognition diagnostics expose both the explicit death summary and the currently relevant negative-experience cues.

## Attribution limits

These are time-linked observations, not proof of physical cause. A status or environmental cue that precedes death may be correlated with another unseen cause. The explicit damage-source event is stronger evidence that an entity caused a damage event, but it still does not prove it was the only or ultimate cause of death. The diagnostics keep `causal_claim_allowed=false`.

The eight-observation window is short-term working memory and resets with a new brain connection. Learned associations and death episodes remain persistent in SQLite. This first pass does not solve long-delay credit assignment or guarantee improved survival.

## Validation before use

Run the complete JavaScript and Python suites locally, then repeat controlled survival scenarios using an isolated database and checkpoint. Pay particular attention to status-effect sensing, death after damage, repeated exposure, and whether MINEBRAIN changes later decisions. Do not treat a passing unit test as proof that survival behavior improved.
