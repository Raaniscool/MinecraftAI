# Neural Inventory, Entity, and Block Interaction

## Authority boundary

The neural policy chooses which action to take and which observed target or inventory slot to use. The body adapter exposes current observations and available operations, validates the exact selected target against live Minecraft state, executes the requested API call, and records the result. It does not decide what MINEBRAIN should equip, craft, store, eat, attack, or interact with.

## Policy actions

The current 37-action ActorCritic policy exposes:

**Movement**
- `idle`, `forward`, `backward`, `strafe_left`, `strafe_right`, `jump`, and `forward_jump`.
- `sneak_forward`, `sprint_forward`, `sneak`, `backward_jump`, `sneak_backward`, `sneak_left`, `sneak_right`, `sprint_left` and `sprint_right` (forward-diagonal sprinting), and `sprint_jump`.
- `look_left`, `look_right`, `look_up`, and `look_down`.
- `swim_up` and `swim_down` (mapped to Mineflayer's jump and sneak controls while in water).

**Inventory and interaction**
- `inventory_select_hotbar`, `inventory_equip`, and `inventory_unequip`.
- `open_interactable`, `window_click`, `window_close`, and `activate_block`.

**World actions**
- `interact_entity`, `attack_entity`, `craft_item`, `gather_resource`, `eat_food`, `investigate`, and `place_block`.

The body adapter exposes these as neural-policy-selectable actions or combinations of Mineflayer controls. Look actions rotate the camera by a bounded increment. Swimming actions map to Mineflayer's jump and sneak controls for vertical movement in water. v11 checkpoints migrate to v12 by preserving all 25 existing policy outputs and zero-initializing the 12 new movement logits. Older v10 and earlier migrations remain supported.

For `place_block`, the policy chooses a nearby placement candidate and inventory slot. The placement sensor supplies up to eight empty target positions beside visible solid support blocks and reports registry-backed block items from inventory, including non-full blocks such as torches. The policy can choose from main inventory, hotbar, and offhand slots (9 through 45).

Dynamic masks report which parameter indices are currently available. They are validity checks, not preferences or priorities. The model chooses among the available actions and parameters.

## Block placement

The placement sensor reports candidate target coordinates, supporting block type and position, face direction, and distance. It separately reports inventory slots containing items that have matching block registry entries. This includes some non-full blocks, not only full cubes. The policy chooses a target index and inventory slot. The adapter does not decide where to build or which material to use. It rechecks that the support block is unchanged, the target is still empty, the same block item remains in the selected slot, the face geometry matches the target, and the target remains within reach. It then attempts that exact placement and checks the resulting block type.

Some blocks have face-specific or state-specific placement rules. A candidate may therefore be rejected by Minecraft even though its support and target positions are geometrically valid. The adapter reports that failure rather than selecting a different material, face, or location.

This is a primitive placement capability, not a house-building planner. It does not choose a building design, build sequence, wall shape, shelter location, or strategic purpose. Those decisions must emerge from the neural policy using the observations and available placement actions.

## Entity interactions and attacks

Nearby entities are exposed using their registry type ID, name, type, relative position, and distance. There is no hard-coded hostile/safe entity label in the policy observation. `interact_entity` can target an observed, interactable non-player entity. `attack_entity` accepts the living-mob categories present in the versioned entity registry: `hostile`, `animal`, `passive`, `ambient`, `water_creature`, and the legacy/general `mob` category. These categories are not threat ratings; peaceful and hostile entities remain distinguishable only through their observed registry information and experience. Player entities, projectiles, objects, vehicles, and non-mob `living` entities such as armor stands are excluded.

The Python action mask, body adapter, and attack executor share the same entity-type predicate. They also recheck that the selected entity still exists, is within reach, and is visible. They do not select a different entity, equip an item, or decide whether an interaction is strategically useful.

Attacking currently confirms that the attack command was issued, not that the target took damage. Reliable target-health or damage-event confirmation is still needed before combat outcomes can be accurately measured.

## Gathering and crafting

The block sensor supplies up to eight candidates from its current common-block catalog. The policy chooses the target index; the adapter revalidates and executes that exact target.

The crafting sensor discovers currently craftable outputs from the supported output catalog and supplies up to eight candidates. The policy chooses the output index; the adapter revalidates the selected recipe and verifies inventory changes. This is not a general learned recipe system: the current catalog and candidate limit restrict what the policy can choose.

No autonomous resource-priority or recipe-priority controller is used by the normal policy path. Manual console commands remain a separate operator-control path and may use helpers to fulfil a direct instruction. Manual outcomes are not neural-policy training examples.

## Eating and survival

Recognized food inventory slots are exposed as available parameters. The policy chooses a slot through `eat_food`; the adapter verifies that the same item remains in that slot and checks whether hunger increased. There is no automatic hunger threshold that decides when to eat.

The food catalog is currently hand-maintained and finite. Items absent from it are not offered as food candidates yet. Expanding the food metadata is a perception improvement, not a reason to hard-code when MINEBRAIN should eat.

## Curiosity

The curiosity sensor records observed blocks, entities, items, regions, and environmental patterns, then stores questions derived from those discoveries. Up to eight open questions are exposed. The policy chooses which question to attend to through `investigate`.

At present, selecting a question records attention only. It does not start a scripted experiment, navigate to a location, or choose a follow-up interaction. The policy must use its ordinary actions to gather further evidence.

## Manual commands

The terminal can accept explicit user instructions such as stop, resume, gather a specified resource category, find food, craft, eat, or investigate. Bounded helpers may execute those direct requests. They are not autonomous policy decisions, and their outcomes are kept separate from neural-policy training.

## Current limitations

- The observation and parameter heads expose at most eight resource, recipe, curiosity, placement, or nearby-entity candidates. Candidate generation and truncation can bias what the policy sees.
- Resource, crafting-output, and food catalogs are finite and hand-maintained. Placement only offers inventory items with matching block registry entries.
- Some block items have face-specific or state-specific placement restrictions. Minecraft may reject a policy-selected combination even when it is geometrically valid; the adapter reports the rejection rather than substituting another option.
- Some Mineflayer interactions may not work for every entity or workstation type; adapters record failures instead of substituting another action.
- The `investigate` action records attention only. The model must independently choose subsequent actions.
- Attack execution does not yet confirm actual target damage.
- A working adapter is not proof of a learned skill. Compare frozen untrained and trained checkpoints across repeated held-out scenarios and measure real outcomes.
