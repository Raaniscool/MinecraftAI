# Autonomous Block Actions

## Purpose

This milestone lets MINEBRAIN make bounded, rule-based decisions to break common resource blocks and place occasional route markers. It is separate from the neural movement policy and from A* path planning. The controller makes explicit decisions from the block registry, nearby world state, inventory contents, and recent travel distance.

This is an initial autonomous decision layer, not a learned construction skill or a full survival planner.

## Enable

Start the Minecraft server and Python brain normally. In the third PowerShell window:

    cd "$HOME\Documents\MinecraftAI"
    $env:MINEBRAIN_AUTONOMY = "blocks"
    node .\src\body_agent.js

The autonomous controller waits six seconds after spawning, then evaluates its next action every 20 seconds. It pauses A* only when it has selected a real block interaction. Idle evaluations leave the current route alone.

To turn it off, press Ctrl+C in the body-agent window. In that same PowerShell window, clear the setting before a normal restart:

    Remove-Item Env:MINEBRAIN_AUTONOMY -ErrorAction SilentlyContinue

Then launch the body normally:

    node .\src\body_agent.js

Do not set `MINEBRAIN_TASK=break_dirt` at the same time. Autonomous mode takes precedence over that one-shot test.

## What it can select

The common-block catalog is built against the active Minecraft registry, so names that do not exist in the current game version are ignored.

Catalog families include:

- Overworld wood families: oak, spruce, birch, jungle, acacia, dark oak, mangrove, cherry, pale oak, and bamboo blocks.
- Wood components: planks, stairs, slabs, fences, fence gates, doors, trapdoors, pressure plates, buttons, signs, hanging signs, leaves, and saplings.
- Common stone: stone, cobblestone, stone bricks, granite, diorite, andesite, deepslate, tuff, calcite, sandstone, and related common variants.
- Basic terrain: dirt, grass blocks, coarse/rooted dirt, mud, sand, gravel, and clay.
- Selected ground cover and common utility-free blocks.

The catalog knows about wood components such as planks, buttons, pressure plates, stairs, fences and doors, but the first autonomous resource selector does not dismantle those structural pieces. It currently chooses raw logs/bamboo, natural raw stone, and basic terrain for resource gathering. Processed stone blocks such as polished stone and stone bricks are also marked structural and are not automatic targets. The components remain available for future goal-specific actions. Containers and utility blocks such as chests, barrels, furnaces, crafting tables, hoppers, and dispensers are excluded.

## Decision rules

Each cycle checks inventory and nearby reachable blocks:

1. If wood materials are below eight items, select a nearby log or wood block.
2. If stone materials are below eight items and a compatible pickaxe is in inventory, select a nearby common stone block and equip a compatible tool when needed.
3. If terrain materials are below eight items, select a nearby dirt, grass, sand, gravel, clay, or mud block.
4. If no resource action is needed, and MINEBRAIN has traveled at least 24 horizontal blocks since its last marker, it may place one route marker using a surplus stack of at least four common building blocks.

The controller searches within six blocks and requires blocks to be visible and diggable. It never selects the block directly supporting MINEBRAIN. Structural wood components are not automatic resource targets, and the protected utility-block list is not mined.

## Limits and safety

- Autonomous mode is opt-in with `MINEBRAIN_AUTONOMY=blocks`; regular navigation runs are unchanged.
- Maximum of 12 successful autonomous block actions per body-agent run.
- Decision interval is 20 seconds, after a six-second initial delay.
- A recognized hostile within the existing evasion distance pauses new actions. An active dig is cancelled when the threat scan detects a nearby hostile.
- A* is paused only while a selected break/place action executes, then resumes.
- Block placement is limited to a single ground-supported route marker beside the bot. It will not build towers, bridge gaps, or place blocks inside the bot's own feet/head column.
- Placement uses a common material stack with at least four items, preserving the remaining stack.
- Every break and placement is checked against the resulting world block and recorded as a verified, failed, interrupted, or skipped event.
- After a verified break, the controller makes one bounded attempt to approach a nearby item-drop entity and verifies collection with the `playerCollect` event or an inventory increase plus entity disappearance. The post-break scan can search up to 16 blocks and uses a capped navigation timeout. This is not a persistent long-distance item-retrieval planner.
- The interactive body-agent console adds repeatable `collect wood [amount]`, `collect stone [amount]`, and `collect dirt [amount]` goals. These commands reuse the protected resource catalog, route toward visible resources within a bounded scan, and repeat safe gathering cycles until the requested inventory count is reached. Each manual command has a separate 64-successful-action ceiling and stops after 120 unsuccessful search cycles; background autonomy retains its own 12-action run limit. The exact resource selector is still hand-authored, not learned.
- The catalog can classify common blocks, but it cannot currently determine whether a raw log, stone, or terrain block was placed by a player or is part of a player-built structure. Do not enable autonomous mode near builds you want preserved. Test in an expendable area or a backed-up world.
- This is a hand-authored decision policy. PPO does not yet choose block targets or placement locations.

## Useful events

- `block_autonomy_enabled`
- `block_autonomy_decision`
- `block_autonomy_idle`
- `block_autonomy_paused`
- `block_break_started`
- `block_break_verified`
- `block_break_failed`
- `block_break_interrupted`
- `block_place_started`
- `block_place_verified`
- `block_place_failed`
- `block_autonomy_action_finished`
- `block_autonomy_limit_reached`

These events are stored in the existing SQLite event log and can be inspected by run ID.

## Tests

Run the autonomous block tests:

    node --test .\tests\block_autonomy.test.js

Run the block, navigation, and interaction regression tests:

    node --test .\tests\block_autonomy.test.js .\tests\block_interaction.test.js .\tests\goal_navigation.test.js .\tests\navigation_safety.test.js

## Acceptance test

In a safe, expendable area, MINEBRAIN should:

1. Start autonomous mode and record a `block_autonomy_decision`.
2. Choose an accessible resource block based on a low inventory category.
3. Break it and verify the position becomes air.
4. Leave protected utility blocks and its supporting block untouched.
5. Continue its planned route after the interaction.
6. When given surplus common blocks and enough route travel, place one marker and verify the placed block.
7. Stop after the configured action limit.
