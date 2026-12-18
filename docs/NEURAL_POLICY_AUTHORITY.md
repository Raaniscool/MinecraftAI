# Neural Policy Authority

## Non-negotiable architecture rule

The neural policy is the only component that chooses gameplay strategy. It decides whether to move, stop, explore, approach, retreat, fight, eat, gather, craft, or interact. The body adapter may execute a selected action, report its outcome, and reject technically invalid or impossible requests. It must not replace a valid policy choice with a different gameplay choice.

## Component classification

| Component | Classification | Allowed responsibility |
|---|---|---|
| Mineflayer body adapter | Capability / interface | Connect to Minecraft, expose sensors, execute the selected action |
| Observation encoder | Observation | Convert measured world state into policy inputs |
| Inventory and interaction perception | Observation | Report visible slots, entities, blocks, and available operations |
| SQLite experience store | Memory | Persist observations, decisions, transitions, and outcomes |
| Cognitive memory | Memory / learned context | Retrieve past experiences and update statistical associations |
| ActorCritic policy | Decision-maker | Select actions and action parameters |
| PPO trainer | Learning mechanism | Update policy parameters from recorded transitions |
| Reward calculation | Learning signal | Score observed outcomes; must not directly issue commands |
| Mineflayer pathfinder | Capability | Execute a destination only when explicitly requested by the policy or user |
| Block, crafting, food, and combat adapters | Capabilities | Execute a requested operation and return verified results; never schedule it independently |
| Safety / lifecycle checks | Technical boundary | Enforce pause, shutdown, dead/disconnected state, invalid arguments, and API constraints only |

## Changes in this milestone

- Removed the hostile safety layer's ability to replace a neural movement action with a flee, jump, or redirected movement action.
- Removed the automatic spawn-time pathfinder goal. A* remains a movement utility, not an independent explorer.
- Kept observation of nearby hostiles, health, hunger, path affordances, and world state. These are inputs the policy can learn from.
- Kept user pause, shutdown, death, action validation, and bounded action durations as technical constraints.

## Remaining audit work

The current body still contains opt-in or user-command-driven symbolic routines for block gathering, crafting, curiosity experiments, food search, and survival fallback. Some routines are exposed as neural actions, but their internal target selection and item selection are still symbolic. They must be reviewed individually:

1. A neural action may request a capability, but its adapter must not silently choose a different strategic target or chain unrelated goals.
2. Any timer that starts gameplay behavior without a current neural decision must be removed or made explicitly user-controlled.
3. Hardcoded catalogs may describe API affordances and item/block metadata, but must not encode priorities or goals for the policy.
4. Reward signals must be based on measured outcomes and tested for credit assignment. A negative reward alone does not guarantee the policy learns the causal action that produced it.
5. Navigation, combat, and world-action execution must return success/failure and relevant observations so the next policy decision can use the result.

## Validation standard

A component is not considered learned merely because the bot can perform the behavior. For each skill, compare a frozen untrained baseline with trained checkpoints across repeatable seeds and scenarios. Report action distributions, outcomes, survival, reward components, and uncertainty. Do not describe a skill as learned until performance improves on held-out scenarios.

## Known limitation

This change removes two major independent decision paths, but it is not yet a complete conversion of the repository. The symbolic adapters and opt-in schedulers still require a systematic pass. Live Minecraft validation is also required before claiming behavioral success.
