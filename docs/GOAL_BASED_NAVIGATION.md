# Goal-Based Navigation

## Purpose

This milestone gives MINEBRAIN an explicit destination and a route planner. The body still uses the existing Mineflayer connection, SQLite memory bridge, Python policy service, and local safety supervisor.

The planner uses the `mineflayer-pathfinder` A* implementation. It is a deterministic navigation controller, not a learned neural capability.

## How destinations are selected

The first destination is a waypoint 24 blocks east of the bot's position when it spawns. When a waypoint is reached, the navigator selects the next 24-block waypoint in a clockwise cardinal sequence: south, west, north, then east again. Each new waypoint is calculated from the bot's current position.

The waypoint uses an X/Z goal with a two-block arrival radius, so the route does not require the destination to be at the same Y coordinate.

## Route planning and replanning

The pathfinder computes a route through Minecraft's movement graph using A*. It follows that route through Mineflayer controls. The library can update a route when blocks or chunks change, and exposes path update/reset events that MINEBRAIN records in its event memory.

The initial movement configuration is intentionally conservative:

- No block breaking.
- No block placing or 1x1 tower building; the scaffolding item list is empty.
- No parkour jumps.
- Maximum planned drop-down: one block.
- No planned sprinting.
- Higher cost for liquids and entities.
- Known hostile mob types are placed in the pathfinder's avoid set.
- Lava and fire block IDs are added to the avoid set when present in the server registry.

If the pathfinder reports `noPath` or `timeout`, goal control stops and the existing neural policy plus reactive safety layer can take over. A failed route is recorded rather than silently treated as a successful trip.

## Hostile response

The body continues to scan nearby entities. When a recognized hostile mob is within the existing six-block evasion threshold, the goal navigator immediately clears its active path goal while retaining the destination in memory. The existing reactive safety layer then chooses a locally safe direction away from the threat. When no recognized hostile remains within that threshold, the navigator restores the previous goal and A* plans the route again.

This is a first integration. It does not guarantee escape from every mob or terrain configuration.

## Keeping PPO data valid

While A* owns movement, the neural policy's proposed movement action is not executed. The body records a `control_override` event. The Python brain persists the affected transition in SQLite but excludes it from PPO and discards any partial on-policy rollout, just as it does for reactive safety overrides.

This prevents training the neural policy as though its unexecuted action moved the player.

For a clean pathfinding field test, start the brain in frozen baseline mode:

    .\.venv\Scripts\python.exe -m brain.server --baseline --seed 20261209

The neural action is still generated and recorded, but the A* planner controls movement until it pauses or reports that no route is available.

## Installation and validation

After pulling the changes:

    npm install

Run JavaScript syntax checks and navigation tests:

    node --check .\src\goal_navigation.js
    node --check .\src\body_agent.js
    node --test .\tests\goal_navigation.test.js .\tests\navigation_safety.test.js

Run the Python test suite:

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

## What to look for in a live run

- `navigation_goal_set`: the current waypoint and its direction.
- `navigation_path_update`: A* success, partial, timeout, or no-path result.
- `navigation_path_reset`: the reason the route was reset, such as a changed block or loaded chunk.
- `navigation_goal_reached`: the bot arrived within the waypoint radius.
- `navigation_goal_failed`: no path was found and planner control stopped.
- `navigation_suspended` / `navigation_resumed`: hostile evasion took control temporarily.
- `control_override`: the neural policy action was not executed because A* owned movement.

## Limitations

- Destinations are simple cardinal waypoints, not semantic goals such as a village, cave entrance, or resource.
- The planner is not trained and does not learn routes from experience.
- The route depends on Mineflayer's loaded world data and supported movement rules.
- The current planner does not collect items, open containers, or make strategic decisions.
- Hostile avoidance and the reactive escape layer remain limited by the existing entity allowlist and local scan.
- Field behavior has not been validated on the user's Windows machine yet.

The first acceptance test is modest: MINEBRAIN should reach at least one waypoint without digging or building, avoid obvious hazards in the planned route, record path updates, and correctly pause/resume for a nearby recognized hostile.
