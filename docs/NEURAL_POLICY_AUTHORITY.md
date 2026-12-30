# Neural Policy Authority

## Core rule

The neural policy is the autonomous gameplay decision-maker. It chooses whether to move, eat, gather, craft, investigate, attack an entity, interact with an entity, place a block, or do nothing. Adapters may expose available information, validate a selected action, execute it, and report the outcome. They must not replace the policy's choice with a different gameplay decision.

## Component responsibilities

| Component | Responsibility |
|---|---|
| Mineflayer body adapter | Observe Minecraft state, expose action affordances, execute the selected action, and report the result |
| Observation encoder | Turn measured state and available candidates into policy inputs |
| Inventory, block, crafting, and entity perception | Describe what is currently visible or possible; do not choose the agent's goals |
| SQLite experience store | Persist observations, decisions, transitions, events, and training metrics |
| Cognitive memory | Recall prior experiences and update statistical associations from outcomes |
| ActorCritic policy | Choose gameplay actions and conditional target parameters |
| PPO trainer | Update policy weights from recorded experience |
| Reward calculation | Score measured state changes and verified outcomes; never issue commands |
| Mineflayer pathfinder | Execute a concrete destination supplied by an explicit operator command; it does not explore or set goals |
| Movement, block, crafting, food, interaction, and attack adapters | Execute the exact selected action and return a measured result |
| Lifecycle boundary | Enforce user pause, shutdown, death/disconnection, malformed actions, and Minecraft API constraints |

## Decisions moved out of helper systems

- Removed the strategic safety override. No mob-distance, low-health, or group-size rule can force MINEBRAIN to flee, jump, or change direction.
- Removed hard-coded hostile mob classification from policy observations. The policy receives nearby entity type IDs, positions, and distances without a hostile or attackable-hostile label.
- Replaced the attack_hostile action with attack_entity. The policy can select any nearby non-player mob, without a hostile-versus-peaceful classification; the action mask and executor both reject players and non-mob entities, then revalidate identity, reach, visibility, and the attack API. The executor does not choose a target or equip a weapon.
- Removed the peaceful-mob interaction allowlist. The policy can select any nearby non-player entity for the generic entity-interaction capability, and the adapter attempts only that selected entity.
- Removed mob-name avoidance from pathfinding. Pathfinding is limited to an explicit operator destination and uses world geometry constraints, not a mob danger taxonomy.
- Removed automatic pathfinder waypoint selection, compass-direction exploration, spawn-time navigation, and implicit roam fallbacks.
- Removed threat-triggered cancellation of ordinary movement choices and automatic hunger/eating or crafting/gathering schedulers from the normal policy loop.
- Removed automatic dropped-item pickup after a policy-selected block break. Drops remain observations; the policy chooses any follow-up movement or pickup action available to it.
- Removed automatic weapon selection. MINEBRAIN must choose and equip its own held item through inventory actions before attacking.
- Removed implicit resource and recipe selection when a neural action lacks an explicit target. The body validates the selected candidate and rejects stale or unavailable targets.

## Information and action boundaries

The policy receives:
- Health, hunger, position, orientation, velocity, ground state, inventory, and equipment.
- Nearby entity registry IDs, relative positions, and distances. The network is not told which entity types are dangerous.
- Generic entity interaction and attack candidate masks that exclude players. This is a multiplayer identity boundary, not a mob danger judgment.
- Visible resource candidates, craftable recipe candidates, open curiosity questions, placement candidates with support/face geometry, and short-range terrain affordances.
- Statistical memory features derived from past entity-associated health changes and recalled episodes.

The policy's action vocabulary contains 23 actions, and model checkpoints use model version 10 with observation schema v9 (805 features). The action vocabulary includes place_block, with conditional parameters for a candidate placement position and an inventory slot. The placement sensor supplies up to eight nearby empty positions adjacent to visible solid support blocks, plus inventory slots 9 through 45 containing items with matching block registry entries. That includes some non-full items such as torches. The policy chooses both the material slot and position; the adapter revalidates the exact slot, support block, target position, face, and live reach before attempting placement. The 64 new placement features are zero-initialized when migrating older checkpoints, and the new action logit row is also zero-initialized. Older v8 checkpoints that used the former hard-coded entity semantics additionally have the old interact/attack rows and shared entity-index head reset.

## Explicit operator commands

Terminal commands such as stop, resume, gather wood, find food, craft, eat, and investigate are direct operator instructions. Some use bounded helper routines to carry out exactly the requested command. They are a separate manual-control path, and their outcomes are not neural-policy training examples.

The pathfinder remains available as an execution tool only for a concrete destination supplied by such a command. The explore and resume commands return control to the neural policy; they do not start a route or select a compass direction.

## Validation standard

A working executor is not proof that the policy has learned a skill. Compare a frozen untrained baseline with trained checkpoints across repeatable seeds and held-out scenarios. Report action distributions, measured outcomes, survival, reward components, and uncertainty. Do not claim a skill is learned until held-out performance improves.

## Known limitations

- The policy still sees bounded candidate slots. Resource, recipe, curiosity, and placement candidate lists are curated by perception and currently expose at most eight targets each.
- Resource, food, supported crafting, and placeable-block catalogs are finite. Placement currently exposes visible empty positions adjacent to solid support blocks; some material/face combinations may be rejected by Minecraft and recorded as failed attempts.
- The investigate action currently records attention to a selected question; the model must use ordinary actions to gather evidence afterward.
- The attack and interaction capabilities reject player targets. This guard is intentionally retained to prevent the bot from issuing those actions against other players.
- Entity harm memory is statistical, not causal. Several nearby entities can share credit for a health change, and the policy must learn what associations are useful.
- Attack execution confirms that an attack command was issued, not that the target took damage. Better target-outcome confirmation is needed before combat reward can be trusted.
- No live Minecraft test has been performed for this refactor. Passing unit tests do not demonstrate learned navigation, survival, or combat.

The next development work should expand the policy's observation and action vocabulary, remove candidate-order bias, and provide better outcome measurements. It should not add a second gameplay planner.
