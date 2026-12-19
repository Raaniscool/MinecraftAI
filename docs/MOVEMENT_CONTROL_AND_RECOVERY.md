# Movement Control and Recovery

## Authority rule

The neural policy owns normal autonomous movement. It receives position, velocity, orientation, nearby entities, health, hunger, and short-range terrain affordances. It chooses the next primitive movement action. The body adapter executes that action and records the result; it does not replace it with a flee, dodge, jump, or directional command.

The old strategic safety selector has been removed. Mob classification and terrain scanning are observations only. There is no safety-override movement owner, and the movement-authority module rejects attempts to register one.

## Movement owners

| Owner | Priority | Responsibility |
|---|---:|---|
| Neural policy | 40 | Normal autonomous movement selected by the model |
| Pathfinder | 60 | Execute one concrete destination supplied by an explicit operator command |

Only these two owners are authorized. The pathfinder cannot start a route by itself. Its public navigation API accepts a specific position through `goTo(position)`; it has no autonomous `start`, waypoint-provider, direction-cycle, or threat-suspension method.

The `explore` and `resume` console commands now return control to the neural policy. They do not launch an A* route or select a direction. The pathfinder is used only for direct destinations in explicit manual commands, such as approaching a resource named by a gather command. Once that destination is reached or its bounded route attempts fail, it releases movement.

## Pathfinding as an execution capability

A* remains useful when an operator command has already supplied a destination. The pathfinder may calculate a route to that point, but it does not choose what MINEBRAIN should want to do next.

For those explicit routes, the adapter configures conservative movement constraints: it cannot dig, build towers, place scaffolding, open doors, or fall more than one block. Lava and fire blocks are excluded, and hostile entities are assigned a path cost/avoidance rule for this operator-directed route. These are path-execution constraints, not autonomous survival priorities.

The navigator retries the same selected destination after bounded `noPath`, timeout, or stuck results. Horizontal progress of at least 0.18 blocks resets the stuck timer; vertical bobbing does not count as progress. After the configured retry budget is exhausted, the navigator clears the destination and releases movement rather than inventing a new goal.

## What the policy sees

The observation includes four relative terrain affordance scans: forward, left, right, and back. Each reports whether the sampled route is clear, requires a step-up, is blocked, contains lava, has a drop, or is unknown. Nearby hostile entities, distances, positions, and counts are also observation data.

The body does not translate those observations into a strategic response. It does not force retreat when a hostile is close, veto movement because of a mob-distance threshold, suspend the policy's attack decision, or interrupt a selected mining action solely because a mob entered a radius. The policy must learn what actions tend to produce useful outcomes from the observations and feedback.

## Validation

Unit tests cover explicit-destination-only pathfinding, one-shot completion, bounded retries, stuck detection, terrain scanning, and the absence of the old safety-selector API. They do not prove that MINEBRAIN has learned navigation or survival. Live Minecraft testing and comparisons between frozen untrained and trained checkpoints are still required.
