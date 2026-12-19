# Neural Policy Authority

## Core rule

The neural policy is the gameplay decision-maker. It chooses movement, whether to fight or retreat, whether to eat, and which visible resource, recipe, hostile, or curiosity question to act on. The body adapter may validate and execute a selected action, but it must not replace a valid policy choice with a different gameplay choice.

## Component responsibilities

| Component | Responsibility |
|---|---|
| Mineflayer body adapter | Connect to Minecraft, measure world state, execute the selected action, and report the result |
| Observation encoder | Convert the measured state and candidate affordances into policy inputs |
| Inventory and interaction perception | Report available inventory slots, nearby entities, blocks, and operations |
| SQLite experience store | Persist observations, decisions, transitions, events, and training metrics |
| Cognitive memory | Recall prior experiences and update statistical associations |
| ActorCritic policy | Choose the gameplay action and its conditional target parameters |
| PPO trainer | Update policy weights from recorded experience |
| Reward calculation | Score measured state changes and verified action outcomes; never issue commands |
| Mineflayer pathfinder | Provide path execution only for an explicit user destination; it is not started as an automatic explorer |
| Block, crafting, food, and combat adapters | Execute a supplied target/action and return a measured result |
| Lifecycle boundary | Enforce user pause, shutdown, death/disconnection, malformed actions, and API constraints |

## Changes in the neural-authority refactor

- Removed the body loop's hostile safety override. A nearby mob is now an observation, not a command to flee. The policy can choose attack_hostile or movement actions such as backward and strafe_left.
- Removed threat-based action vetoes and automatic pathfinder suspension from the normal policy action path.
- Removed the spawn-time pathfinder goal. The policy's movement actions now control normal autonomous movement.
- Removed the automatic eating supervisor and the scheduled block-gathering, crafting, and curiosity-experiment loops.
- Added separate candidate observations for up to eight nearby resource blocks, eight craftable outputs, and eight open curiosity questions.
- Added conditional target heads/masks so the policy chooses a candidate index for gather_resource, craft_item, investigate, and attack_hostile, plus a food inventory slot for eat_food.
- Removed automatic weapon selection from combat execution. The policy must equip the item it wants to use through its inventory actions before choosing to attack.
- Removed the automatic dropped-item pickup after a neural-selected block break. Item drops remain observations; movement and collection decisions are left to the policy.
- Removed implicit resource/recipe selection when a capability receives no explicit decision. Adapters validate the supplied target and reject stale or unavailable candidates.
- Expanded the observation/model schema to v8 (741 features). The policy receives 144 candidate features for resources, recipes, and curiosity questions, plus 31 navigation/vertical-state features: vertical position, vertical velocity, block-below type, and six terrain-status flags plus distance for each of four movement directions. Existing v5/v6/v7 checkpoints are migrated by preserving their learned input weights, moving the memory tail when needed, and zero-initializing only newly introduced columns. Training optimizer state is reset when migration changes the input shape.

## What remains intentionally separate

Explicit terminal commands such as stop, resume, gather wood, find food, craft tools, and eat are operator instructions, not autonomous policy decisions. The manual command path can still use bounded helper routines to fulfil a direct request. Those outcomes are kept separate from neural-policy training. Normal autonomous behavior does not depend on those commands or on background schedulers.

The pathfinder and other Minecraft APIs remain capabilities. Keeping an executor or utility library does not make it a second AI decision-maker, as long as it only executes a destination or operation that was explicitly selected by the neural policy or the user.

## Validation standard

A component is not considered learned merely because the bot can perform the behavior. For each skill, compare a frozen untrained baseline with trained checkpoints across repeatable seeds and held-out scenarios. Report action distributions, outcomes, survival, reward components, and uncertainty. Do not describe a skill as learned until performance improves on held-out scenarios.

## Known limitations

- Live Minecraft Java 1.21.11 validation has not yet been performed for this refactor.
- The policy can choose the supplied candidates and now receives per-direction path affordances, but candidate discovery still uses bounded perception catalogs and finite observation slots. The policy cannot choose a resource or recipe it was not shown.
- The path scan samples only short distances in four relative directions. It does not provide a complete world map, so it cannot guarantee that a longer route is safe.
- Combat execution currently confirms that an attack command was issued, not that damage was dealt. A reward for attack_hostile should wait for reliable damage/target-outcome confirmation.
- Entity harm memory remains statistical and can share credit among several nearby entity types. It is not causal understanding.
- Policy authority does not imply learned competence. The expanded action and parameter heads still need training and comparative evaluation.
