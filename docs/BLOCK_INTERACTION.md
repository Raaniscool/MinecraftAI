# Block Interaction: First Breaking Trial

## Purpose

This milestone adds a small, opt-in world interaction capability. It is deliberately separate from the neural movement policy and the A* route planner.

The first experiment is limited to breaking one nearby ground-cover block. MINEBRAIN does not continuously mine, strip-mine, or choose arbitrary blocks.

## Current behavior

When the body agent is started with the environment variable `MINEBRAIN_TASK=break_dirt`, it waits briefly after spawning and then:

1. Searches within four blocks for a visible, reachable `dirt`, `grass_block`, or `pink_petals`.
2. Refuses to target the block directly supporting the bot.
3. Rechecks the block immediately before acting.
4. Temporarily stops A* navigation and ignores neural movement commands while the dig is in progress.
5. Calls Mineflayer's dig action once.
6. Reads the same world position again and reports success only if it now observes air.
7. Resumes A* navigation after the interaction finishes.

A grass block is included because breaking it normally yields dirt. Pink Petals is a decorative ground-cover block that naturally generates in cherry grove biomes. This is a one-block capability test, not yet an inventory-aware resource-gathering system.

## Enable the one-block trial

Start the Minecraft server and Python brain as usual. In the third PowerShell window, start the body agent with:

    cd "$HOME\Documents\MinecraftAI"
    $env:MINEBRAIN_TASK = "break_dirt"
    node .\src\body_agent.js

The task runs at most once per body-agent process. To return to normal navigation-only behavior in that PowerShell window:

    Remove-Item Env:MINEBRAIN_TASK -ErrorAction SilentlyContinue

Then start the body agent normally:

    node .\src\body_agent.js

## Events to inspect

- `block_task_started`: the one-block trial started.
- `block_break_started`: a target block was selected and digging began.
- `block_break_verified`: the target position was observed as air.
- `block_break_unverified`: the dig call returned, but world state did not confirm removal.
- `block_break_skipped`: no safe target was available or the target changed.
- `block_break_failed`: Mineflayer reported a dig error.
- `block_break_cancel_requested` / `block_break_interrupted`: a nearby hostile caused the active dig to stop.
- `block_task_result`: the overall trial result.
- `control_override`: policy movement was ignored while the interaction controller owned the bot.
- `navigation_goal_set`: A* resumed after the interaction.

## Safety and scope

- The feature is opt-in and does nothing during ordinary runs.
- Only `dirt`, `grass_block`, and `pink_petals` are valid targets.
- The directly supporting block under the bot is excluded.
- Digging is limited to a single block per process run and a short search radius.
- The navigation planner is paused during digging so pathfinder movement does not compete with the interaction.
- If a recognized hostile approaches during the dig, MINEBRAIN requests that the active dig stop and resumes threat handling.
- This one-shot smoke test does not verify inventory collection or place blocks. The separate opt-in autonomous controller now includes tool-aware resource breaking and verified route-marker placement; see [AUTONOMOUS_BLOCK_ACTIONS.md](AUTONOMOUS_BLOCK_ACTIONS.md).

## Tests

Run the block-interaction tests:

    node --test .\tests\block_interaction.test.js

Run the block interaction and navigation regression tests together:

    node --test .\tests\block_interaction.test.js .\tests\goal_navigation.test.js .\tests\navigation_safety.test.js
