# MINEBRAIN Interactability Layer

## Goal

Give the neural policy a reusable set of ways to inspect and interact with its own inventory and nearby Minecraft blocks. The body exposes observations, affordances, and low-level API calls. It does not choose what to store, craft, equip, or process.

The first slice adds inventory actions and generic container interaction. It is not yet a complete workstation system.

## Current architecture

```text
Minecraft / Mineflayer state
        |
        v
Node body observation
  - player inventory snapshot
  - up to 8 nearby entities and safe entity affordances
  - nearest hostile mob features
  - up to 8 nearby interactable blocks
  - persistent curiosity/question summary
  - active window type, slots, cursor item
        |
        v
Python observation encoder (schema v5)
  - body state
  - 46 player inventory slots
  - interactable target features
  - up to 90 active-window slots
        |
        v
Neural ActorCritic
  - 22 action choices
  - conditional parameter heads
        |
        v
SQLite + PPO transition
  - operation
  - selected parameters
  - observation / outcome
        |
        v
Node body adapter
  - re-validates target and slot
  - executes the Mineflayer operation
  - records result
```

The policy chooses the operation and any required parameters. Dynamic masks only remove options that are unavailable in the current observation. The Node adapter validates them again against the live game state.

## Implemented in this slice

### Player inventory

- Existing 46-slot inventory snapshot is retained.
- The neural input now includes per-slot item registry ID, stack count, and durability fraction where relevant.
- The policy can select one of nine hotbar slots.
- The policy can request equipping an observed, occupied main-inventory or hotbar slot into one of the six equipment destinations.
- The policy can request unequipping one of the six equipment destinations.
- The policy can use an ordinary left or right click on an inventory slot.

### Containers

- Detects nearby chests, trapped chests, and barrels.
- Observes up to eight nearby interactables in distance order.
- Opens a supported container after checking that it is still present, visible, and within 4.5 blocks.
- Observes the container window type, slot count, slot contents, player-inventory region, and cursor item.
- Exposes ordinary left/right slot clicks and window close.
- Slot clicks can be repeated as separate neural decisions to pick up an item and place it into another slot.
- Shift-click, number-key click, drop click, drag click, and double click are not exposed in this first slice.

### World and curiosity actions

- Activates visible buttons, levers, doors, trapdoors, fence gates, bells, and note blocks through a bounded `activate_block` action.
- Interacts with visible nearby allowlisted peaceful entities through `interact_entity`. Player entities and recognized hostile mobs are excluded by a second body-side validation.
- Requests a recipe-aware crafting cycle through `craft_item`. The existing crafting controller checks version-matched recipes and verifies the resulting inventory output.
- Requests one bounded safe resource-gathering action through `gather_resource`. The existing block controller protects utility/structural blocks, checks tool requirements, verifies removal, and attempts nearby drop pickup.
- Uses an allowlisted food item through `eat_food` when hunger is low, a known food item is available, and no nearby recognized hostile is present.
- Uses one defensive `attack_hostile` action against a recognized hostile Minecraft mob within 4.5 blocks and in view. The body never targets players or peaceful entities, revalidates the mob immediately before the action, applies an attack cooldown, and temporarily equips/restores a known sword or axe when one is in inventory.
- Selects a persistent open question through `investigate`. In opt-in `curious` mode, a separate scheduler also attempts one bounded investigation after spawn and then every 15 seconds. The curiosity ledger stores questions about first-seen blocks, entities, items, and environment patterns, then records experiment outcomes and evidence. Failed questions are retried after a cooldown and can eventually be parked instead of being asserted as facts. Exploration-pattern questions remain open until a later observation provides more evidence.
- All world actions are disabled while a container or entity interaction window is open. The body rechecks range, visibility, target allowlist, and current world state immediately before execution.
- No player-versus-player action is exposed to the neural policy. Defensive combat is restricted to recognized hostile mobs only.

### Neural decision model

- Observation schema v5 has 524 input features.
- The action vocabulary has 22 choices: nine movement actions, six inventory/container operations, and seven world/curiosity operations.
- A shared neural trunk produces operation logits, value estimates, and conditional parameter logits.
- Parameter heads cover nearby container target, nearby block-activation target, nearby safe entity, window slot, mouse button, inventory slot, equipment destination, and hotbar slot.
- PPO recomputes the masked joint log probability of the selected operation and its selected parameters.
- Model checkpoints use v5 filenames. Existing v3 and v4 checkpoint files are preserved and are not silently loaded into the new architecture because the action and observation schemas changed.
- Selected action parameters are persisted with decisions and transitions. SQLite schema v4 stores parameter JSON columns and migrates older databases in place; the v5 neural observation/action schema does not require a database schema bump.

## Catalog and support status

The catalog now exposes bounded open or activate adapters for more workstation families. “Supported” means the body can call the matching Mineflayer interaction method and verify that a window or activation request was accepted. It does **not** mean MINEBRAIN has a complete recipe, smelting, enchanting, brewing, or workstation strategy.

| Block family | Adapter exposed |
|---|---|
| Chest, trapped chest, barrel | Open, inspect, click, close |
| Crafting table, stonecutter, loom, cartography table, grindstone, brewing stand, smithing table, lectern | Generic block-window open, inspect, click, close |
| Furnace, blast furnace, smoker | Furnace-window open, inspect, click, close |
| Anvil | Anvil-window open, inspect, click, close |
| Enchanting table | Enchantment-window open, inspect, click, close |
| Bed, campfire, composter, cauldron | Bounded block activation request |
| Buttons, levers, doors, trapdoors, fence gates, bells, note blocks | Bounded block activation request |

A runtime capability check rejects an operation when the installed Mineflayer method is unavailable. The neural action mask only exposes nearby candidates whose adapter is marked implemented and currently in range.

## What this does not claim

- A randomly initialized policy does not know how to manage inventory or use a chest. The network has the action vocabulary and can sample valid actions, but useful behavior must be learned.
- PPO still uses spatial novelty as its baseline objective. The current feature branch adds small, bounded shaping rewards for successful neural action outcomes, including gathering, crafting, eating, investigation, and selected interactions. These rewards indicate successful adapter outcomes, not task mastery or proof of improved behavior.
- Some workstation adapters only open a window or issue a basic activation request. Input/fuel management, crafting recipes at workstations, smelting goals, brewing, enchanting, and other specialized strategies still need dedicated controllers and live testing.
- The item and block registry IDs are currently encoded as normalized numeric identifiers. A learned categorical embedding or token encoder would be a stronger representation.
- The interaction catalog is not a learned concept system. It is a bounded list of game affordances that the body can currently expose. Curiosity questions are a persistent symbolic research queue, not proof of human-like understanding.
- No live Minecraft 1.21.11 field test has been completed for this new interaction slice. Unit tests and CI cannot prove that every container interaction works in the live server.

The curiosity navigator, crafting controller, and block-autonomy controller remain symbolic body-side systems. The neural policy can request bounded capabilities, but the symbolic controllers still choose the concrete recipe/resource operation. The experiment ledger distinguishes an action succeeding from a question being answered; environmental-pattern questions collect repeated route-arrival evidence and can become `evidence_ready` without being marked answered.

## Validation

Run the complete JavaScript test suite:

    npm test

Run the Python policy and memory tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests_python -v

Focused JavaScript tests:

    node --test .\tests\interactability.test.js .\tests\interaction_action_adapter.test.js

For the first live field test, use a simple test area with one chest, one barrel, and a few distinct item stacks. Verify that MINEBRAIN can observe the items, open the container, pick up a stack with one click, place it in a different slot with a second click, observe the changed inventory/window state, and close the window. Check the SQLite decision, interaction, and next-observation records. Keep a copy of the existing database and checkpoints before the first schema/model upgrade.

## Next work

1. Complete live Minecraft 1.21.11 testing for chest, barrel, crafting-table, furnace-family, generic workstation, and activation adapters.
2. Add verified input/output workflows for furnace-family blocks and specialized workstation strategies.
3. Add richer outcome checks for inventory clicks, equip/unequip operations, and workstation state changes.
4. Compare shaped-policy checkpoints against the frozen baseline across repeated, comparable runs. Do not treat rising reward alone as evidence of learning.
5. Improve the neural representation with learned item/block embeddings and a learned model of action consequences. Keep strategy decisions in the neural system.
