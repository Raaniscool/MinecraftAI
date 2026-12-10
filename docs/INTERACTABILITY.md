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
  - up to 8 nearby interactable blocks
  - active window type, slots, cursor item
        |
        v
Python observation encoder (schema v3)
  - body state
  - 46 player inventory slots
  - interactable target features
  - up to 90 active-window slots
        |
        v
Neural ActorCritic
  - 15 action choices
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

### Neural decision model

- Observation schema v3 has 465 input features.
- The action vocabulary has 15 choices: the original nine movement actions plus six inventory/container operations.
- A shared neural trunk produces operation logits, value estimates, and conditional parameter logits.
- Parameter heads cover nearby target, window slot, mouse button, inventory slot, equipment destination, and hotbar slot.
- PPO recomputes the masked joint log probability of the selected operation and its selected parameters.
- Model checkpoints use v3 filenames. Existing v2 checkpoint files are not overwritten or silently loaded into the new architecture.
- Selected action parameters are persisted with decisions and transitions. SQLite schema v4 adds parameter JSON columns and migrates older databases in place.

## Catalog and support status

The observation catalog recognizes the requested block families, but only containers listed as implemented below can currently be opened through this layer.

| Block | Current status |
|---|---|
| Chest | Open, inspect, click, close |
| Trapped chest | Open, inspect, click, close |
| Barrel | Open, inspect, click, close |
| Crafting table | Detected, interaction adapter not yet implemented |
| Furnace | Detected, interaction adapter not yet implemented |
| Bed | Detected, interaction adapter not yet implemented |
| Campfire | Detected, interaction adapter not yet implemented |
| Composter | Detected, interaction adapter not yet implemented |
| Stonecutter | Detected, interaction adapter not yet implemented |
| Loom | Detected, interaction adapter not yet implemented |
| Cartography table | Detected, interaction adapter not yet implemented |
| Blast furnace | Detected, interaction adapter not yet implemented |
| Smoker | Detected, interaction adapter not yet implemented |
| Grindstone | Detected, interaction adapter not yet implemented |
| Anvil | Detected, interaction adapter not yet implemented |
| Enchanting table | Detected, interaction adapter not yet implemented |
| Brewing stand | Detected, interaction adapter not yet implemented |
| Smithing table | Detected, interaction adapter not yet implemented |
| Cauldron | Detected, interaction adapter not yet implemented |
| Lectern | Detected, interaction adapter not yet implemented |

## What this does not claim

- A randomly initialized policy does not know how to manage inventory or use a chest. The network has the action vocabulary and can sample valid actions, but useful behavior must be learned.
- The current PPO reward is still the existing spatial exploration objective. It does not yet reward useful inventory management, item transfer, successful processing, or learning new interaction consequences.
- The item and block registry IDs are currently encoded as normalized numeric identifiers. A learned categorical embedding or token encoder would be a stronger representation.
- The interaction catalog is not a learned concept system. It is a bounded list of game affordances that the body can currently expose.
- No live Minecraft 1.21.11 field test has been completed for this new interaction slice. Unit tests and CI cannot prove that every container interaction works in the live server.

The existing symbolic exploration, crafting, and block-autonomy controllers remain separate opt-in scaffolding. They are not the neural interaction policy and should not be treated as learned intelligence.

## Validation

Run the complete JavaScript test suite:

    npm test

Run the Python policy and memory tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests_python -v

Focused JavaScript tests:

    node --test .\tests\interactability.test.js .\tests\interaction_action_adapter.test.js

For the first live field test, use a simple test area with one chest, one barrel, and a few distinct item stacks. Verify that MINEBRAIN can observe the items, open the container, pick up a stack with one click, place it in a different slot with a second click, observe the changed inventory/window state, and close the window. Check the SQLite decision, interaction, and next-observation records. Keep a copy of the existing database and checkpoints before the first schema/model upgrade.

## Next work

1. Complete live chest/barrel field testing and repair any Mineflayer 1.21.11 differences.
2. Add reliable post-action feedback and an interaction learning signal. A successful click or inventory delta is an outcome observation, not an automatic intrinsic reward.
3. Add furnace-family support using their input, fuel, output, and progress state.
4. Add workstation-specific adapters, then world interactions such as beds, campfires, composters, cauldrons, and lecterns.
5. Improve the neural representation with learned item/block embeddings and a learned model of action consequences. Keep strategy decisions in the neural system.
