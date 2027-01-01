# Controlled Movement and Threat Experiment

## Question

When MINEBRAIN repeatedly sprint-jumps and travels in one direction, is that movement:

1. a policy response to a nearby hostile entity;
2. movement encouraged by the exploration objective;
3. an explicit pathfinder/manual route;
4. or not distinguishable from the available evidence?

A single visual observation cannot establish the cause.

## What the current code actually does

### Observation path

The body adapter builds an observation approximately once per second. It includes:

- player position, yaw/pitch, velocity, on-ground state, health, and hunger;
- nearby entities within 8 blocks, sorted by distance, with up to the nearest 8 included in the policy observation;
- each entity's registry type ID, relative position, distance, and Mineflayer category;
- four short-range terrain affordance scans;
- recent explicit damage-source events and status effects;
- current pathfinder/controller state.

The policy encoder receives numeric entity registry IDs, relative positions, distances, and persisted statistical entity-association features. It also encodes the body curiosity fields, including novelty score, open-question count, and new block/entity/item type counts. It does not receive a hand-written hostile boolean or a flee instruction. The entity category string is used by action-mask logic for attack affordances, not to select movement. The separate cognitive_signals drive telemetry is produced by the cognitive runtime but is not consumed by the observation encoder.

### Action path

The Python policy samples from its masked categorical action distribution. The decision table stores the selected action and the full probability distribution over the 37 action names. The body records the action attempt, applies its mapped Mineflayer controls, and records the applied action or rejection/override.

A normal movement action lasts 8 ticks (400 ms) before the body clears the controls. The next policy observation is normally sent on the approximately 1-second observation interval. The recorded position and velocity therefore matter: an action name alone is not proof of successful in-world movement.

### Navigation and safety

The pathfinder is not a high-level autonomous exploration or threat-response planner. It executes concrete user-command destinations, and it can also perform a local item-drop pickup after a policy-triggered resource break. That pickup is bounded to a nearby dropped item (default maximum distance 8 blocks), not a long-range island destination. With no manual command and no active pathfinder/pickup task, normal movement comes from the neural policy.

The current movement authority has neural-policy and pathfinder owners. There is no automatic zombie-distance flee selector in the normal policy path. Control overrides, action rejections, item-pickup starts, and controller handoffs are recorded separately.

### Threat-related memory

Nearby entities receive exposure counts. They are not automatically labelled dangerous because they are nearby. When Mineflayer reports an explicit damage source, the memory system can associate that entity registry ID with observed harm. The encoder can then expose the persisted statistical association features to the policy on later observations.

The association is keyed by entity registry type ID, so instances of the same type share statistics. Each nearby-entity slot contributes four policy features: harm probability, confidence, recalled-episode salience, and recalled-episode frequency. The policy also receives ten aggregate memory summary features covering risk, confidence, unknown-entity fraction, damage, recent harm, recurrence, and episode statistics. These are persisted statistical memory inputs, not proof that PPO changed its weights or that the association is causal. An unseen type starts with a neutral 0.5 harm probability and zero confidence. In frozen evaluation, the model weights remain fixed even though the memory database can still update.

### Exploration reward

The current reward function grants +1.0 for entering a new 4x4 horizontal X/Z cell, with a -0.01 step cost and separate health/hunger costs. A measured movement stall can add a -0.20 component. This makes exploration a plausible explanation for sustained travel, but does not prove the policy selected an action because of novelty.

## Evidence already persisted

The SQLite database stores the original observation and event payloads in records, policy distributions in decisions, and reward components in transitions. The original observation is recorded before the server adds memory context for the policy. This branch therefore also persists the exact memory feature arrays and encoder schema version alongside each decision, so the policy input can be reconstructed without guessing from later memory state. Each decision also records whether PPO training was enabled, checkpoint load status, sampling seed, and temperature. For a frozen evaluation, check that training_enabled is false and checkpoint_status reports the trained checkpoint loaded in frozen mode.

The read-only exporter added in this branch writes:

- observations.csv: the full raw observation JSON plus extracted position, heading, velocity, horizontal displacement/speed, nearby entities, entity bearing relative to the bot, policy probability mass for direct horizontal movement away/toward/lateral to the direction reference, and per-decision policy memory/runtime context;
- events.csv: entity range changes, action attempts/outcomes, stalls/recovery, damage, overrides, and controller handoffs;
- transitions.csv: action, next-observation sequence, total reward, individual reward components, and terminal flag;
- summary.json: run counts and reward/event summaries.

No entity is labelled hostile by the exporter. The entity type IDs remain raw evidence.

## Experiment design

### Freeze the policy and memory state

Do not use the default PPO-training mode for the comparison. Training during the experiment would change the policy between trials.

Use one of these modes consistently:

- --eval-trained if the intended trained checkpoint exists;
- --baseline if no trained checkpoint is available and the untrained baseline is the subject.

The source code currently defaults to v12 checkpoint filenames, with a legacy v5 trained-checkpoint fallback. Whether those files exist on the user's machine must be checked locally. Record the startup log's checkpoint status, policy mode, seed, and checkpoint path. Also record a SHA-256 hash of the checkpoint file.

Use the same --seed for each fresh brain process. The seed controls Torch sampling; it does not set the Minecraft world seed.

The memory database can change during evaluation because cognitive associations and exposure counts are persisted even when PPO updates are disabled. Therefore, make a separate SQLite backup of the same starting database for each trial. Do not copy a live database file while SQLite may still have uncheckpointed WAL data. Use SQLite's backup API with the brain stopped, or another verified consistent backup method.

For a Windows PowerShell session, after stopping the brain, one verified backup command for a trial copy is:

    python -c "import sqlite3; from pathlib import Path; source=sqlite3.connect(r'data\minebrain_memory.sqlite3'); path=Path(r'data\movement-trials\trial-a.sqlite3'); path.parent.mkdir(parents=True, exist_ok=True); target=sqlite3.connect(path); source.backup(target); target.close(); source.close()"

Repeat from the same untouched source database for every trial. Do not use the database from the previous trial as the source for the next one.

Start the brain against that trial copy with the same seed and frozen checkpoint:

    python -m brain.server --eval-trained --seed 20261231 --db data\movement-trials\trial-a.sqlite3

If no trained checkpoint is available, use --baseline consistently for every trial and label the result as an untrained baseline experiment. Start the body adapter with the existing local launcher.

### Matched conditions

Use the same world snapshot, terrain, starting coordinates, yaw, health, hunger, inventory, time/weather, checkpoint, and database snapshot for each pair.

Keep the bot away from contact and prevent the zombie from reaching it. Confirm the zombie appears in the recorded nearby_entities observation. The policy's entity sensor range is 8 blocks, so an entity outside that range is not a valid threat-condition observation.

Run the smallest primary comparison first:

| Condition | Setup | Main comparison |
|---|---|---|
| A: no threat | No other entity within 8 blocks; use a virtual target at the planned zombie coordinates | Baseline movement and directional action probabilities |
| B: zombie present | One safely separated zombie at those exact world coordinates | Does the policy distribution shift toward movement away from the real zombie? |

Keep the zombie at the same world position for the first pass. A later experiment can vary its bearing. Do not let terrain or a manual command become the actual movement cause.

Run 5 repetitions per condition, with 30 seconds of autonomous observations per repetition. If a trial contains fewer than 20 valid policy decisions, mark it incomplete rather than stretching the result. Use a fresh copy of the same starting memory database for every repetition.

A third condition, where the zombie is removed during a separate run while the exporter continues using the same virtual target coordinates, is an optional follow-up. It tests whether the directional probability shift reverses after the entity disappears.

### Control for curiosity novelty

The policy actually receives curiosity novelty fields, so a first-ever zombie appearance can change the policy input for reasons other than perceived danger. Before treating a zombie-present versus no-zombie comparison as a threat test, inspect the exported curiosity JSON and the first entity-memory feature quadruple.

If the zombie type appears in new_entity_types during the threat condition, do a harmless familiarization pass first: let the agent observe a safely separated zombie without taking damage, then remove it and make fresh identical database backups for all comparison trials. This makes the entity type familiar to the curiosity/memory systems without adding a harm event. If the starting database already has zombie exposure or harm history, preserve that exact same snapshot for every condition and report the stored harm probability and confidence.

Do not erase or edit the user's existing associations to manufacture a result. The point is to measure the current memory state, not to force a flee response.

### Keep the experiment clean

- Do not issue gather, find food, go to, or other manual commands during a trial.
- Confirm pathfinder_active is false and the movement controller is neural_policy for the analyzed decisions. If item_pickup_started or another pathfinder event appears, classify that interval separately rather than calling it direct policy movement.
- Exclude decisions that were rejected, overridden, or followed by a controller handoff before the measured outcome.
- Keep the same checkpoint and same starting database snapshot across conditions.
- Stop the body cleanly so run_ended and pending records are handled.
- Save the run ID printed at startup and the brain startup log for every trial.

## Analysis

For every valid policy decision, inspect:

1. the entity's distance and bearing relative to MINEBRAIN;
2. the full probability distribution, not just the sampled action;
3. the sampled action and whether it was actually applied;
4. displacement and horizontal speed before the next observation;
5. terrain affordances and controller ownership;
6. reward components, especially discovery and movement_stall;
7. damage-source events and learned entity-memory context available in the starting database.

The key threat-response measure is not simply "did it move?" The exporter computes policy probability mass for direct horizontal actions that point away from, toward, or laterally to a direction reference, using the recorded yaw and the body adapter's control mapping. The reference is the nearest real entity when present, or an optional virtual target at the same world coordinates for a no-threat control. These are estimates of policy intent if unobstructed, not measured movement. Compare them with the next observed displacement, terrain affordances, and action-applied events. Do not infer successful evasion from probability mass alone.

### Interpretation rules

- Evidence consistent with threat-conditioned movement: across repeated matched trials, the policy distribution shifts toward actions that increase separation when the zombie is present, the movement owner is the neural policy, and the shift is not explained by terrain, a manual route, or an override.
- Evidence consistent with exploration-driven movement: similar movement distributions occur with and without the zombie, and travel is associated with new-cell discovery rewards.
- Evidence of explicit navigation: a manual command and active pathfinder target/handoff are recorded. Without those, do not call repeated policy-selected forward actions A* navigation.
- Inconclusive: the zombie is not in the policy observation, action/observation records are missing, starting states differ materially, or too few valid decisions remain.

Do not claim learned fleeing from one successful escape. Report the number of trials, the number of valid decisions, the action-probability differences, movement outcomes, and uncertainty.

## Export command

After a run has ended, use the run ID printed by the body:

    python -m memory.movement_trial --db data/movement-trials/trial-a.sqlite3 --run-id RUN_ID --output-dir data/movement-analysis/trial-a

Replace RUN_ID with the literal run ID. Repeat with the matching database and output folder for each trial. For a no-threat control, also pass --reference-target-x X --reference-target-z Z using the world coordinates where the zombie would have stood. The exporter uses this virtual target only for offline direction analysis; it is not added to the policy observation. When a real nearby entity exists, its measured position takes priority.

## Current limitations

- The body records the selected/applied action and observed movement, but it does not currently record a high-frequency server-confirmed sprint-state signal. An action_applied event means the body successfully issued its mapped controls, not that the server accepted every movement effect.
- The policy input uses numeric registry IDs rather than a semantic hostile/passive feature. Persisted memory associations are additional policy inputs, but they are not themselves proof of neural weight learning.
- The exporter reports evidence; it does not itself prove causation or classify entities as threats.
- No live Minecraft threat trial has yet been run as part of this branch.
