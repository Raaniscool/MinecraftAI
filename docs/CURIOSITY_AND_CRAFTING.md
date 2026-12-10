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

The existing \`blocks\` mode remains available. The new \`curious\` mode combines bounded block experiments with novelty-driven exploration, full inventory perception, and recipe-aware crafting.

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

## Important distinction: symbolic controller versus learned policy

The curiosity navigator, crafting controller, and resource-break controller remain symbolic body-side systems. The separate Interactability Layer now adds a version-3 neural observation encoder that includes player inventory slots, nearby interactable affordances, and open-window slot contents. Its 15-action ActorCritic can select inventory/container operations and their parameters, and PPO persists and trains on those selected parameters. This makes the operations available to the neural policy; it does not mean the policy has learned useful inventory management or workstation skills. The current PPO reward is still spatial exploration, not a dedicated interaction-learning objective. See [Interactability Layer](INTERACTABILITY.md) for its boundaries and current support.

Likewise, the current resource-break controller remains a bounded hand-authored policy. After a verified break, it now makes one bounded attempt to approach a nearby item-drop entity and confirms collection from the `playerCollect` event or an inventory increase plus entity disappearance. It does not yet plan multi-step gathering trips or seek drops from far away.

## Timings

- Initial block-action scan: six seconds after spawn; then every 20 seconds.
- Curiosity perception: immediately after spawn; then every five seconds.
- First crafting decision: 12 seconds after spawn; then every 30 seconds.
- Inventory signature check: once per existing one-second observation cycle.

## Tests

Run the focused tests:

    node --test .\tests\inventory_perception.test.js .\tests\curiosity.test.js .\tests\crafting_autonomy.test.js .\tests\goal_navigation.test.js

Run the full suite:

    npm test

A passing unit suite is not a substitute for a live field test on the local Minecraft 1.21.11 server. Confirm that curiosity selects different exploration headings, inventory snapshots show occupied and empty slots correctly, and crafted outputs are actually present after crafting.
