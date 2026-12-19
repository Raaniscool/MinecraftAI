# Curiosity, Inventory, Crafting, and Policy Control

## Core rule

The neural policy makes autonomous gameplay decisions. The body adapter observes the Minecraft world, presents available affordances, executes the exact action and target chosen by the policy, and reports the result. It must not select a substitute target or decide that MINEBRAIN should eat, fight, flee, gather, craft, or explore.

No background food supervisor, scheduled gathering routine, crafting planner, scripted curiosity experiment, or automatic exploration route is part of the normal body loop.

## Curiosity is currently perception and memory

Every five seconds, the curiosity sensor records newly observed nearby block, entity, item, region, and environment-pattern information. It can generate persistent questions from those discoveries. This is a memory and observation process; it does not choose a movement destination.

Up to eight eligible questions are included in observations. The neural policy chooses whether to attend to a question through the investigate action. At present, that action records which question the policy selected. It does not launch a hidden experiment or automatically move the bot. The policy must make any follow-up movement or world interaction through its ordinary action choices.

The old novelty-scored waypoint selector has been removed. The curiosity module no longer chooses compass directions or asks A* to explore a region.

## Gathering

The resource sensor presents a bounded set of visible supported blocks, including their type, position, distance, category, and tool affordance. The policy chooses a candidate index. The body rechecks that the same block is still at the observed position and is still supported before issuing the dig command.

The gather executor does not choose a different resource, equip a tool for the policy, navigate to a dropped item, or automatically pick up the drop after a policy-selected break. Those choices remain with the policy. Explicit operator commands such as collect wood 8 are a separate manual-control path and may use a small helper to carry out the requested command. Manual-command outcomes are not used as neural-policy training examples.

## Crafting

The crafting sensor discovers currently craftable supported outputs and exposes up to eight candidates. The policy chooses the output index. The executor revalidates that the selected output can still be crafted and verifies the resulting inventory change.

Crafting remains limited by a finite output catalog and fixed candidate slots. The policy cannot choose a recipe that perception does not expose. The explicit console craft command is a manual operator request and may use the manual recipe helper; it is not evidence that the neural policy learned to choose recipes.

## Eating

Food inventory slots are included in the policy observation when their item names are recognized by the current food catalog. The policy chooses an inventory slot through eat_food; the adapter verifies that the item still occupies that slot and checks whether hunger increased after consumption.

There is no autonomous hunger-threshold supervisor that decides when MINEBRAIN must eat. The current food-name catalog is still hand-maintained, so not every edible Minecraft item is necessarily exposed yet. The explicit console eat command is a manual operator request and remains separate from neural-policy learning.

## Entity interaction and attacks

Nearby entities are presented by registry type ID, position, relative position, and distance. They are not tagged as hostile or safe for the neural network. The policy chooses an exact entity index through interact_entity or attack_entity.

The entity adapters exclude players, revalidate the selected entity, check reach and visibility, and call the corresponding Mineflayer API. They do not select a target, equip a weapon, or decide whether the entity should be attacked or interacted with. Attacking a passive entity may be a poor choice; MINEBRAIN must learn from the consequences and measured feedback.

The attack executor currently confirms that an attack command was issued, not that the target took damage. Combat learning therefore needs reliable target-outcome confirmation before its rewards can be trusted.

## Movement

The neural policy controls ordinary movement using its movement action set. The observation includes position, velocity, orientation, nearby entities, and short-range terrain affordances. Entity sensing and path scanning provide information only; they do not pick an action for the policy.

The A* pathfinder is retained as an execution tool only for an explicit destination supplied by a manual operator command. It has no autonomous waypoint sequence or default exploration direction. The explore and resume commands return control to the neural policy rather than starting A* movement. See Movement Control and Recovery.

## Manual commands are a separate control path

The console can accept direct operator requests such as stop, resume, gather a specified resource category, find food, craft, eat, and investigate. Some of these high-level manual commands use bounded helper logic to fulfil the explicit request. They are not autonomous neural decisions and their outcomes are kept separate from neural-policy training.

## Current limits and next research work

- Candidate observations are bounded. The policy chooses among the candidates it is shown, not every block, recipe, or question in the full world.
- The resource catalog covers a selected set of common blocks rather than every possible block.
- The crafting output catalog and food-name catalog are still hand-maintained and should be broadened without adding strategic priorities.
- Candidate ordering and the eight-slot limit can bias what the policy sees. A later version should rotate or expand candidate exposure without adding a script that chooses the desired target.
- The investigate action currently records attention only. A later design should let the policy use ordinary movement and interaction actions to gather evidence itself.
- Combat records attack issuance but does not yet confirm damage to the selected target.
- A working capability is not proof of a learned skill. Compare frozen untrained and trained checkpoints on repeatable held-out scenarios before claiming improvement.

These limitations should be addressed by expanding what the policy can observe and what actions it can request, not by adding another scripted controller that makes gameplay decisions.
