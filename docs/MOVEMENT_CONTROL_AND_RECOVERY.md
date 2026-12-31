# Movement Control and Recovery

## Authority rule

The neural policy owns normal autonomous movement. It receives position, velocity, orientation, nearby entity IDs and positions, health, hunger, and short-range terrain affordances. It chooses the next primitive movement action. The body adapter executes that action and records the result; it does not replace it with a flee, dodge, jump, or directional command.

There is no mob taxonomy or strategic safety selector in the observation/action path. Nearby entities are presented as generic observations. No distance-to-mob, mob-count, or low-health rule can force a movement choice.

## Movement owners

| Owner | Priority | Responsibility |
|---|---:|---|
| Neural policy | 40 | Normal autonomous movement selected by the model |
| Pathfinder | 60 | Execute one concrete destination supplied by an explicit operator command |

Only these two owners are authorized. The pathfinder cannot start a route by itself. Its public navigation API accepts a specific position through goTo(position); it has no autonomous start, waypoint-provider, direction-cycle, or threat-suspension method.

The explore and resume console commands return control to the neural policy. They do not launch an A* route or select a direction. The pathfinder is used only for direct destinations in explicit manual commands, such as approaching a resource named by a gather command. Once that destination is reached or its bounded route attempts fail, it releases movement.

## Pathfinding as an execution capability

A* remains useful when an operator command has already supplied a destination. The pathfinder may calculate a route to that point, but it does not choose what MINEBRAIN should want to do next.

For those explicit routes, the adapter configures conservative world-geometry constraints: it cannot dig, build towers, place scaffolding, open doors, or fall more than one block. It excludes lava and known contact-damage hazards, including fire, campfires, magma blocks, cactus, berry bushes, powder snow, and wither roses. The same hazards are reported by terrain sensors using the existing `lava` affordance label, so that feature now means "damaging terrain" rather than only liquid lava. It does not use a hand-written list of mobs to avoid. These are path-execution constraints, not autonomous survival priorities.

The navigator retries the same selected destination after bounded noPath, timeout, or stuck results. Horizontal progress of at least 0.18 blocks resets the stuck timer; vertical bobbing does not count as progress. After the configured retry budget is exhausted, the navigator clears the destination and releases movement rather than inventing a new goal.

Item-drop collection first installs the same conservative path profile used for explicit destinations: no digging, towers, parkour, sprinting, door opening, or drops greater than one block, plus the same damaging-terrain exclusions. It then uses `setGoal()` and waits for the matching `goal_reached` event. It does not rely on `await pathfinder.goto()`: the repository pins `mineflayer-pathfinder` 2.4.5, whose published implementation can resolve `goto()` after a `noPath` result instead of rejecting it. The upstream project documents this mismatch in [issue #405](https://github.com/PrismarineJS/mineflayer-pathfinder/issues/405) and the correction in [PR #375](https://github.com/PrismarineJS/mineflayer-pathfinder/pull/375). MINEBRAIN treats `partial` path updates as work in progress, and only treats the matching `goal_reached` event as arrival. It rejects `noPath`, `timeout`, and premature path stops, and removes listeners when cancelled.

## What the policy sees

The observation includes four relative terrain affordance scans: forward, left, right, and back. Each reports whether the sampled route is clear, requires a step-up, is blocked, contains damaging terrain (encoded with the existing `lava` status), has a drop, or is unknown. Nearby entity IDs, types, positions, and distances are supplied as generic entity observations, without a built-in danger label.

The action mask excludes player entities from the attack and entity-interaction actions, but does not distinguish hostile mobs from passive mobs. The policy must learn from the results of its choices and the health, hunger, memory, and world-state feedback.

## Validation

Unit tests cover explicit-destination-only pathfinding, one-shot completion, bounded retries, stuck detection, pathfinder-goal ownership handoffs, damaging-terrain scanning, and generic entity observations. They do not prove that MINEBRAIN has learned navigation or survival. Live Minecraft testing and comparisons between frozen untrained and trained checkpoints are still required.

## Neural-policy movement outcome feedback

The body adapter monitors policy actions that request horizontal travel: forward and forward-jump variants, sprint-forward and sprint-jump, backward variants, left/right strafes, sneak strafes, and the two forward-diagonal sprint actions. Pure jump, sneak-in-place, swimming up/down, idle, and camera actions are not counted as horizontal movement attempts.

Horizontal X/Z displacement of at least 0.18 blocks counts as progress. Vertical motion alone does not. Three consecutive no-progress observation samples emit a sequence-tagged `policy_movement_stalled` event. The monitor can carry a streak across short, repeated actions in the same movement group and keeps a brief recovery watch while the policy considers a different action.

Only ordinary bounded policy-action control handoffs preserve that tracking. Manual commands, world operations, pathfinder takeover, death, respawn, disconnect, and shutdown reset it so non-policy movement cannot be credited to an earlier neural action. Malformed position samples are ignored, and telemetry failures do not interrupt the observation loop.

The brain accepts a stall only when the event sequence and action name match the currently pending, attempted, trainable policy action. A matching transition receives a one-time `-0.20` reward component. An overridden transition discards any stored stall signal. The feedback never chooses a direction or issues movement controls; the neural policy remains responsible for the next action.

This is an outcome signal, not proof that the policy has learned recovery. Live Minecraft testing and repeated checkpoint comparisons remain necessary.
