# Phase 2.1: Local Navigation and Threat Awareness

## Why this phase exists

Early live observations showed that MINEBRAIN could keep moving and respawn, but it had no reliable response to cave drops, walls, or attacking hostile mobs. The current work adds a bounded local perception layer and a reactive safety supervisor before attempting full path planning.

This is a prototype, not a claim that the neural policy has learned navigation.

## Local terrain sensors

For each observation, the Mineflayer body probes four directions relative to its current yaw:

- forward
- left
- right
- backward

Each direction is sampled at approximately 1.25 and 2.25 blocks ahead. The body checks the space around the player's feet and head plus floor support within two blocks below. Each path sample is classified as:

- `clear`: the sampled corridor has space and nearby floor support.
- `step_up`: a one-block obstacle appears jumpable with headroom.
- `blocked`: a solid obstacle blocks the corridor.
- `drop`: no floor support is found within the checked depth.
- `lava`: lava is detected in the checked corridor or floor.
- `unknown`: the block data is unavailable or inconclusive.

Unknown terrain is treated as unsafe by the local controller. This avoids deliberately walking into unloaded or unobserved space, but can make the agent stop until the chunk data is available.

These are short-range directional probes, not a full map or a general pathfinder.

## Hostile awareness

The body labels nearby entities from a maintained allowlist of common hostile mob registry names. Players and named player entities are not treated as hostiles. It records the nearest recognized hostile within the existing eight-block observation boundary.

The reactive controller considers a hostile an immediate evasion threat at six blocks or less. If there is a clear route, it selects the direction with the best horizontal alignment away from that mob. It sprints only when the hostile is within 4.5 blocks and the hunger value is above six.

The allowlist is intentionally explicit. It may not recognize every hostile entity or every conditional threat.

## Reactive safety supervisor

The neural policy still proposes one of its existing nine actions. Before applying a movement action, the body checks the latest local terrain scan.

- If the proposed direction is clear, the action is unchanged.
- If a one-block step is detected, a forward action can be upgraded to a forward jump.
- If the proposed direction leads to a drop, wall, lava, or unknown area, the body redirects to a known clear direction.
- If a recognized hostile is close, the body chooses a known safe route away from it and may sprint.
- If no checked direction is safe, it stops rather than intentionally selecting an unknown route.

The body records every intervention as a `safety_override` event, including the policy action, executed action, reason, and any hostile details.

## PPO data integrity

A safety override means the environment did not execute the action sampled by the neural policy. That transition is still stored in SQLite, but is not fed into PPO as if the originally sampled action had been executed. The current partial PPO rollout is discarded when an override occurs, preventing samples on either side of the intervention from being incorrectly treated as one uninterrupted on-policy sequence.

The existing v2 neural architecture and checkpoints are unchanged. This first navigation layer is a deterministic safety supervisor around the v2 policy. A later phase can add these sensors to a new versioned neural input schema and train a separate checkpoint after the sensor behavior has been validated.

## Tests

Run the pure Node.js navigation tests:

    node --test .\tests\navigation_safety.test.js

Check JavaScript syntax:

    node --check .\src\navigation_safety.js
    node --check .\src\body_agent.js

Run the Python unit and integration tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

The tests cover hostile classification, drop detection, alternate-route selection, one-block step handling, hostile evasion, no-safe-route stopping, and excluding safety-overridden samples from PPO.

## Known limitations

- This is local reactive steering, not A* or voxel-level path planning.
- It does not remember a route, set a destination, or plan around an entire cave.
- It only evaluates four short directional corridors.
- It does not yet understand every block shape, fluid, climbable, or hostile mob.
- It may stop near unloaded chunks or tight terrain.
- Evasion is based on the nearest recognized hostile and available local corridors; it is not guaranteed to escape every mob encounter.
- The neural policy does not yet consume the new navigation fields directly. The safety supervisor uses them outside the network.

## Field validation checklist

1. Flat ground: verify all four directions are usually classified as clear.
2. One-block step: verify the controller can choose a forward jump.
3. Shallow cave edge: verify forward movement is redirected before the edge.
4. Wall: verify the controller selects another clear direction or stops.
5. Hostile at different ranges: verify it ignores distant hostiles and evades nearby ones.
6. No clear escape corridor: verify it stops and records the reason.
7. Inspect `safety_override` events and confirm overridden actions are excluded from PPO updates.
8. Observe CPU/server tick impact while the body scans the four directions once per second.

Do not claim navigation improvement until the live field checks pass and repeated runs show fewer falls and more successful evasion than the prior behavior.
