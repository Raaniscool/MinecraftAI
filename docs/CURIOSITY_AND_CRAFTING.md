# General Curiosity, Inventory, and Crafting

## Enable

This is an opt-in mode. Start the Minecraft server and Python brain as usual. In the body-agent PowerShell window:

    cd "$HOME\Documents\MinecraftAI"
    Remove-Item Env:MINEBRAIN_TASK -ErrorAction SilentlyContinue
    $env:MINEBRAIN_AUTONOMY = "curious"
    node .\src\body_agent.js

To stop it, press Ctrl+C. The next normal launch should clear the setting:

    Remove-Item Env:MINEBRAIN_AUTONOMY -ErrorAction SilentlyContinue
    node .\src\body_agent.js

The existing \`blocks\` mode remains available. The \`curious\` mode combines bounded resource gathering, novelty-driven navigation, full inventory perception, recipe-aware crafting, and persistent question generation.

## Live command console

When the body agent is started from an interactive PowerShell window, a command prompt appears after MINEBRAIN spawns:

    MINEBRAIN>

The current bounded command vocabulary is:

| Command | Behavior |
|---|---|
| `help` | Show recognized commands |
| `status` | Show health, hunger, position, inventory, off-hand, pause state, and active command |
| `explore` / `resume` | Return to curiosity-driven exploration |
| `stop` | Pause policy/world actions, stop navigation, and cancel an active dig |
| `collect wood [amount]` | Navigate to visible safe logs and gather until the inventory target is reached |
| `collect stone [amount]` | Gather reachable stone when a compatible pickaxe is available |
| `collect dirt [amount]` | Gather reachable safe terrain blocks |
| `find food` | Search for visible ripe sweet-berry bushes, harvest them, and verify berries entered the inventory |
| `craft tools` | Request one bounded recipe-aware crafting cycle |
| `eat` | Request eating when hunger is low and known food is available |
| `investigate` | Attempt the next eligible saved curiosity question |

Gather amounts default to eight and are clamped to 1–64. Gathering scans visible resource blocks within a bounded range, uses the existing protected-block/tool checks, and returns to exploration when the requested inventory target is met. Each manual gather command has its own 64-successful-action ceiling, separate from the 12-action background autonomy budget. It stops after 120 unsuccessful search cycles (about five minutes) if no reachable source is found. The `find food` command currently forages only ripe sweet-berry bushes (age 2 or higher), with a target of four known food items. It can follow the normal exploration route while searching, approach a visible bush, activate it, and attempt to collect its drop. It checks that the food count increased before recording a successful harvest. The search stops after 60 unsuccessful scans (about 2.5 minutes) and resumes ordinary exploration. It does not yet farm crops, forage apples, fish, or hunt animals.

The parser intentionally rejects unsupported free-form requests rather than inventing an action.

The console currently reads from the body-agent process's interactive standard input. It is not yet a Dashboard chat box and will not appear when the process is launched without a TTY.

## Survival fallback

The legacy body-side automatic-eating supervisor is disabled by default so the neural policy owns the decision to eat. Hunger and available food remain visible to the policy, and `eat_food` remains an available learned action when the inventory contains known food. For a controlled comparison with the old behavior, explicitly set `MINEBRAIN_SURVIVAL_FALLBACK=true`; when enabled, the supervisor checks hunger every four seconds and may automatically eat at or below 8/20 hunger.

This is a fallback, not an autonomous food-foraging system. MINEBRAIN still needs to find, collect, and store food before the supervisor can eat it.

## General curiosity

Curiosity is not a resource priority list. It has a persistent, bounded memory of:

- Horizontal regions visited, grouped into 16-by-16 block cells.
- Block types that have actually been visible nearby.
- Nearby entity types that have been encountered.
- Previously observed combinations of nearby block and entity types.
- Recent exploration destinations and direction choices.

Every five seconds, the body performs a bounded local scan (up to ten blocks, line-of-sight checked) and records first-time discoveries. A* asks the curiosity system for its next waypoint. It favors directions and regions that have received fewer visits, and it uses eight compass directions instead of repeating a fixed four-direction loop.

This is an engineering approximation of curiosity, not a claim that the current neural policy has human-like feelings or understanding. It uses observable novelty and visit counts to decide where to go next. The persistent memory file is:

    data\minebrain_curiosity.json

The file is local runtime state and is ignored by Git.

The curiosity memory also stores up to 64 questions generated from first-seen block types, entity types, item types, and environment patterns. In `curious` mode, the body schedules a bounded experiment after spawn and then every 15 seconds, while the neural `investigate` action can also select an eligible question. Each question tracks its priority, attempts, latest result, and up to eight evidence records. A successful action is no longer automatically treated as a correct answer. Environmental-pattern questions can attach to an existing exploration route, record a fresh bounded observation after route arrival, and become `evidence_ready` after three successful evidence samples. That status means evidence was gathered, not that a causal explanation has been proven. Questions without a safe test remain unresolved or are parked after repeated terminal failures.

## Inventory perception

The body sends a complete 46-slot player inventory snapshot as part of each observation and records an \`inventory_snapshot\` event when its contents change.

The slot map is:

| Slots | Area |
|---|---|
| 0 | Crafting output |
| 1-4 | 2×2 crafting grid |
| 5-8 | Helmet, chestplate, leggings, boots |
| 9-35 | Main inventory |
| 36-44 | Hotbar |
| 45 | Offhand |

The snapshot includes item names, stack counts, item IDs, metadata, durability where available, selected hotbar slot, equipped armor, main hand, offhand, and item totals.

## Crafting experiments

The crafting controller asks Mineflayer's version-matched recipe system which recipes are actually craftable with the current inventory. It does not assume a recipe succeeded: it checks that the expected output appears in inventory.

The first recipe chain can discover planks, sticks, a crafting table, and basic non-combat tools. It can place a crafting table on a nearby safe support block when one is available, then investigate additional safe building and utility recipes. The output filter excludes combat equipment and armor. Each successful output is remembered in:

    data\minebrain_crafting.json

Crafting is limited to one recipe/place action per cycle and a finite action budget per process run. It pauses near recognized hostile mobs and while other world interactions are running.

Mineflayer's recipe lookup is inventory-aware through \`bot.recipesFor\`, and \`bot.craft\` resolves when the inventory has been updated. See the [Mineflayer API](https://github.com/PrismarineJS/mineflayer/blob/master/docs/api.md#botrecipesforitemtype-metadata-minresultcount-craftingtable) and [crafting example](https://github.com/PrismarineJS/mineflayer/blob/master/docs/tutorial.md).

## Expanded neural controls

The version-5 policy adds bounded actions for:

- Activating visible buttons, levers, doors, trapdoors, fence gates, bells, and note blocks.
- Interacting with nearby allowlisted peaceful entities. Player entities and recognized hostile mobs are excluded by the body-side validator.
- Requesting one recipe-aware crafting cycle, a safe resource-gathering cycle, or eating from a known-food allowlist when hunger is low.
- Selecting an open curiosity question for a bounded experiment.

Container operations and inventory selection/equipment remain available. World actions are masked while an interaction window is open. The action mask also requires current visible targets and controller-reported availability for parameterized actions.

The body-side controllers validate every operation again at execution time. Block activation checks the current block, visibility, and reach. Entity interaction checks an allowlist, visibility, and reach. Crafting verifies output in inventory; gathering verifies block removal and pickup evidence; eating verifies the hunger change. These controls make operations selectable, but do not imply that the policy has learned when each operation is useful.

Version 5 uses separate checkpoint files:

    checkpoints\\minebrain_actor_critic_v5.pt
    checkpoints\\minebrain_ppo_v5.pt

Existing version-3 checkpoints are deliberately left unchanged. The larger observation vector and expanded action/parameter heads are schema-incompatible with v3. The baseline PPO objective still rewards spatial novelty and penalizes health loss, hunger loss, and death. This feature branch also adds small, bounded shaping rewards from neural action outcome events for gathering, crafting, eating, investigation, and selected inventory/world interactions. Only outcomes attributed to the neural policy are used for that shaping reward; user commands and autonomous body-side schedules do not train the policy. These signals are early training scaffolding, not proof that the policy has learned useful skills. Compare trained checkpoints with the frozen baseline over multiple comparable runs. See [Interactability Layer](INTERACTABILITY.md) for workstation support and its limitations.

Likewise, the current resource-break controller remains a bounded hand-authored policy. After a verified break, it makes a bounded attempt to approach a nearby item-drop entity and confirms collection from the `playerCollect` event or an inventory increase plus entity disappearance. The pickup scan now extends to 16 blocks for this post-break attempt, with a capped path timeout. The manual `collect` commands can repeat safe gather cycles toward an inventory target, but the symbolic selector still chooses the exact resource block. This is not yet a general long-distance resource expedition planner.

## Timings

- Initial block-action scan: six seconds after spawn; then every 20 seconds.
- Curiosity perception: immediately after spawn; then every five seconds.
- First crafting decision: 12 seconds after spawn; then every 30 seconds.
- Inventory signature check: once per existing one-second observation cycle.
- Curiosity experiment scheduler: first attempt after 10 seconds; then every 15 seconds.
- Survival fallback: disabled by default; set `MINEBRAIN_SURVIVAL_FALLBACK=true` to opt into automatic eating at or below 8/20 hunger.

## Tests

Run the focused tests:

    node --test .\tests\inventory_perception.test.js .\tests\curiosity.test.js .\tests\crafting_autonomy.test.js .\tests\goal_navigation.test.js

Run the full suite:

    npm test

A passing unit suite is not a substitute for a live field test on the local Minecraft 1.21.11 server. Confirm that curiosity selects different exploration headings, inventory snapshots show occupied and empty slots correctly, and crafted outputs are actually present after crafting.
