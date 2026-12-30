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

For those explicit routes, the adapter configures conservative world-geometry constraints: it cannot dig, build towers, place scaffolding, open doors, or fall more than one block. Lava and fire blocks are excluded. It does not use a hand-written list of mobs to avoid. These are path-execution constraints, not autonomous survival priorities.

The navigator retries the same selected destination after bounded noPath, timeout, or stuck results. Horizontal progress of at least 0.18 blocks resets the stuck timer; vertical bobbing does not count as progress. After the configured retry budget is exhausted, the navigator clears the destination and releases movement rather than inventing a new goal.

## What the policy sees

The observation includes four relative terrain affordance scans: forward, left, right, and back. Each reports whether the sampled route is clear, requires a step-up, is blocked, contains lava, has a drop, or is unknown. Nearby entity IDs, types, positions, and distances are supplied as generic entity observations, without a built-in danger label.

The action mask excludes player entities from the attack and entity-interaction actions, but does not distinguish hostile mobs from passive mobs. The policy must learn from the results of its choices and the health, hunger, memory, and world-state feedback.

## Validation

Unit tests cover explicit-destination-only pathfinding, one-shot completion, bounded retries, stuck detection, terrain scanning, and generic entity observations. They do not prove that MINEBRAIN has learned navigation or survival. Live Minecraft testing and comparisons between frozen untrained and trained checkpoints are still required.

## Neural-policy movement outcome feedback

The body adapter also monitors short neural-policy movement actions. Forward and forward-jump actions share a movement group; backward and each strafe direction have their own groups. Horizontal X/Z displacement of at least 0.18 blocks counts as progress. Vertical jumping by itself does not.

Three consecutive no-progress samples emit a `policy_movement_stalled` event. Samples can continue briefly after a bounded action's controls are cleared, and repeated short actions in the same direction share the progress streak. A direction change resets the no-progress counter but keeps a short recovery watch alive while MINEBRAIN considers another action. A longer idle gap, death, respawn, disconnection, or shutdown clears the recovery watch.

Each event carries the observation sequence that selected the action. The brain server accepts the event only when that sequence matches its currently pending policy decision. The matched transition receives a small `movement_stall` reward component (-0.20) exactly once. This gives PPO outcome feedback about an ineffective action without choosing a turn, forcing a jump, or embedding a hand-written recovery direction. A different action can be selected by the policy; the resulting position samples determine whether movement actually resumed.

The Mind dashboard visualizes these events as movement feedback. Its stalled, rechecking, and recovered labels are telemetry interpretations, not subjective emotions and not a steering controller.
