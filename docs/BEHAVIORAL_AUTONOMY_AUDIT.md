# Behavioral Autonomy Audit

Status: source-path review completed on the research branch. This is not yet a
claim that every behavior in the newer local v11 checkout has been audited.

## Principle

The neural policy should choose goals and action targets. Runtime code may report
what the environment makes possible, validate the chosen target, and execute the
requested action. It should not silently replace a missing policy decision with a
handwritten survival or resource strategy.

## Verified policy-path behavior

### Resource gathering

- `block_autonomy.runCycle("neural_policy", plannedDecision)` requires a supplied
  policy decision. If no candidate is supplied it returns
  `neural_resource_target_required`.
- The policy selects a specific candidate index from the observation.
- The executor revalidates the selected candidate against the current world before
  carrying it out.
- The automatic target-priority chooser is only called for
  `trigger === "user_command"`.
- Existing tests cover policy-target requirement and verify that manual gather
  commands do not enable implicit background resource selection.

### Crafting

- `crafting_autonomy.runCycle("neural_policy", plannedDecision)` requires the
  exact recipe candidate supplied by the policy; without it, crafting does not
  begin.
- The exact item and live recipe are rechecked immediately before execution.
- The prior positive output whitelist was removed. Candidate discovery is based
  on the live registry and recipe API, with a rotating bounded window so items
  beyond the first alphabetic slice are not permanently hidden.
- Existing exclusions for restricted/volatile recipe families remain in place.
- The automatic recipe chooser is reserved for explicit user-command handling.
- Tests cover missing-target rejection, registry-backed discovery, rotating
  candidates, and exact recipe revalidation.

### Curiosity

- Perception records newly observed blocks, entities, and items as questions.
- The policy selects the question index to investigate.
- The curiosity component records evidence and question status; it does not
  generate a movement destination or take over navigation.
- The oldest-open-question chooser is only a manual-command fallback.
- Tests verify that the curiosity module does not expose a scripted movement-goal
  selector.

### Navigation and movement

- Navigation accepts a concrete destination from its caller.
- It does not independently invent an exploration destination.
- Movement authority, action duration bounds, pathfinder handoff, and interaction
  window checks arbitrate execution. These are execution/validity controls, not
  goal selection.
- Tests verify that navigation does not move until an explicit target is supplied.

### Inventory and affordance masks

- Action masks are derived from observed inventory, target candidates, equipment,
  and interaction affordances.
- The masks remove invalid parameter indices and unavailable operations. They do
  not select the goal or decide which valid item/target the policy should prefer.
- Food identity is now derived from Minecraft registry food metadata rather than
  a hard-coded vanilla item-name list. The body reports food properties in the
  inventory snapshot; the policy still chooses whether and which slot to eat.

## Changes made in this audit

1. Removed the hard-coded positive crafting-output whitelist and replaced it with
   live registry/recipe discovery plus a rotating bounded candidate window.
2. Kept the explicit restricted-item exclusion and exact recipe revalidation.
3. Removed the static food-name list from both the Node executor and Python action
   mask; food availability now follows registry metadata.
4. Tightened action execution telemetry so generic events cannot be mistaken for
   policy execution. The body emits an immediate `neural_action_attempted` marker
   at dispatch, then a separate outcome event, and the brain matches source,
   policy action, action name, and observation sequence.
5. Separated `attempted` from task `success`: failed actions remain available as
   negative experience when a normal next observation confirms their outcome.
   Pre-dispatch rejections and post-dispatch controller interruptions are excluded
   from predictive learning when no trustworthy interruption-time snapshot exists;
   overridden PPO rollouts are excluded as well.
6. Added an optional `--discovery-reward` parameter. Setting it to zero removes
   the hand-designed cell-discovery bonus while retaining observed health,
   hunger, and terminal-outcome feedback. The default remains unchanged so
   existing experiments are reproducible.

## Deliberately retained

- User-command behaviors such as explicit gather, craft, eat, find-food, and
  investigate commands. These are direct responses to a human instruction, not
  autonomous policy choices.
- Action and parameter validation, live target/recipe checks, inventory identity
  checks, movement ownership, interaction-window arbitration, and database
  integrity checks.
- The bounded resource catalogue and restrictions on protected or unsafe world
  interactions. These define supported/valid affordances; they do not make the
  agent choose a target.
- Reward feedback derived from observed outcomes. Reward definitions influence
  what training optimizes but do not issue actions. Their numeric weights need
  controlled ablation rather than blind deletion.

## Remaining decisions for a later controlled audit

- Compare the default discovery reward against `--discovery-reward 0` across
  matched seeds and worlds before deciding whether to make the zero-bonus profile
  the default.
- Review the block resource catalogue for missing valid resource categories,
  while preserving protected-block and interaction checks.
- Review the curiosity question-generation curriculum. It currently creates
  questions from observed feature novelty; the neural policy chooses which
  available question to investigate.
- Repeat this audit against the user's local v11 source after that checkout is
  made available. The current branch has an older base and does not represent all
  uncommitted local changes.

## Evidence boundary

The audit describes code paths and associated unit-test intent. It does not prove
that MINEBRAIN has learned survival, exploration, crafting, or planning in a live
Minecraft world. Those claims require controlled in-game evaluation.
