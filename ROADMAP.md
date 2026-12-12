# MinecraftAI Roadmap

This roadmap covers the first working prototype, then the research expansions that become possible after it works. Phases are intentionally substantial. Each phase must finish its own research, design, implementation, tests, results, and audit before the next phase is treated as active.


## Fast-track prototype track

To reach a complete working system sooner, the first integrated prototype is being assembled as a vertical slice across the body, sensory, untrained-policy, and persistent-memory work. The phase boundaries remain useful for research and audits, but the project does not need to finish every subtask in strict sequence before the first end-to-end test.

The fast-track slice consists of:
- Mineflayer body with bounded observations and primitive movement controls.
- A small CPU ActorCritic neural network with a 12-feature input and nine discrete action outputs.
- A local-only Node.js/Python JSON Lines bridge.
- Stochastic action selection from the untrained policy, with action duration clamped by the body adapter.
- SQLite storage for observations, events, and the action chosen for each observation.
- A separate model checkpoint, not mixed with experience records.
- Automated unit and TCP integration tests.

**What it proves:** the complete observation -> neural policy -> action -> persistent record loop.

**What it does not prove:** general Minecraft competence or reliable exploration improvement. PPO now has an explicit objective and training implementation, but the trained policy must still be compared against the frozen untrained baseline over repeated runs before any performance claim.

See [docs/FAST_TRACK_PROTOTYPE.md](docs/FAST_TRACK_PROTOTYPE.md) for the current run instructions.

## Phase 0 — Research and architecture

**Objective:** Choose a practical, supportable architecture for a local, CPU-friendly Minecraft AI experiment.

### Work areas
- Compare player-body approaches: a genuine protocol client versus a server-side fake player.
- Verify Minecraft version compatibility across the game server, Mineflayer, Java, Node.js, and Python.
- Define a narrow local communication protocol between game adapter and brain.
- Define the observation boundary and action primitives.
- Design automatic persistent memory and model checkpointing.
- Set resource limits and baseline metrics for the target computer.
- Define what counts as memory, learning, and improvement.

### Deliverables
- `docs/PHASE_0_RESEARCH.md`
- `docs/ARCHITECTURE.md`
- `docs/DECISIONS.md`
- A version matrix and a Phase 1 smoke-test plan.

### Exit gate
- Stack and initial Minecraft version are documented.
- The body approach is justified against alternatives.
- The message schemas and trust boundaries are written down.
- Memory and model weights are explicitly separated.
- Phase 1 can begin without unresolved foundational design questions.

**Status:** Research documented; local version checks and final audit remain.

---

## Phase 1 — Player body and communication bridge

**Objective:** Put one AI-controlled player into a local Minecraft Java world and control it from a separate Python process.

### Build
- A small Node.js Mineflayer adapter.
- A local-only TCP server using JSON Lines.
- A Python bridge client with schema validation and timeouts.
- Start, stop, disconnect, and reconnect handling.
- Basic movement, jump, look, attack/use, hotbar selection, and bounded action duration.
- Minecraft lifecycle events: spawn, health change, death, respawn, disconnect.

### Tests
- Connect to the pinned Minecraft server version using normal Microsoft authentication.
- Confirm that the player appears in-world and can be observed.
- Move in each direction, look around, jump, and stop.
- Verify action limits and that malformed messages are rejected.
- Disconnect and reconnect without corrupting the world.
- Confirm the same account/session is not required to run a second Minecraft client; use a viewer for observation during the bot session.

### Exit gate
One authenticated AI player reliably joins the local server, receives actions from Python, and emits lifecycle events.

---

## Phase 2 — Sensory system

**Objective:** Give the brain a structured but bounded representation of what the player can perceive.

### Build
- A versioned observation schema.
- Position, orientation, health, hunger, selected hotbar slot, and inventory.
- A local block neighborhood and visible/nearby entity observations.
- Relative coordinates and stable registry identifiers.
- Event messages for inventory changes, block changes, damage, death, and respawn.
- A strict observation boundary: no entire-world map, hidden entity list, recipe encyclopedia, or other privileged information.

### Tests
- Compare observations with what is actually visible in-game.
- Check coordinate and orientation correctness.
- Test unloaded chunks and dimension changes.
- Confirm that entities or blocks outside the declared sensor boundary are not leaked.
- Measure observation rate, payload size, and CPU cost.

### Exit gate
The observation stream is repeatable, versioned, bounded, and accurate enough to drive a policy.

### Phase 2.1 — Local navigation and threat awareness

**Prototype implemented; local validation pending.**

- Four short-range directional terrain probes classify clear paths, one-block steps, walls, drops, lava, and unknown terrain.
- Nearby entities are checked against an explicit hostile-mob allowlist.
- A reactive safety supervisor redirects movement away from unsafe corridors and chooses a locally safe route away from nearby hostile mobs.
- Safety overrides are logged, and overridden policy actions are excluded from PPO updates to preserve on-policy training data.
- Existing v2 model architecture and checkpoints remain unchanged.

This is local reactive steering, not full route planning. The neural policy does not yet consume the navigation sensors directly.

See [docs/PHASE_2_NAVIGATION.md](docs/PHASE_2_NAVIGATION.md) for the sensor boundary, override rules, tests, limitations, and field-validation checklist.

### Goal-Based Navigation milestone

**Prototype implemented; local dependency installation, tests, and live field validation pending.**

- Added the pinned `mineflayer-pathfinder` A* planner and a sequence of nearby cardinal waypoints.
- The body follows planned routes and records goal, path-update, reset, and failure events.
- The initial movement profile disables digging, scaffolding, parkour, sprinting, and drops greater than one block; it assigns extra cost to liquids/entities and avoids registered lava/fire blocks and recognized hostile mobs.
- When a recognized hostile approaches, A* pauses and the Phase 2.1 reactive escape controller takes over. The existing route resumes when the hostile is no longer within the evasion threshold.
- Neural actions are recorded but not executed while the planner owns movement. Those transitions are persisted but excluded from PPO so the trainer is not taught from actions the body never performed.

This is deterministic A* navigation, not evidence that the neural policy has learned route planning. The existing Phase 3 exploration-baseline experiment below remains a separate research phase.

See [docs/GOAL_BASED_NAVIGATION.md](docs/GOAL_BASED_NAVIGATION.md) for the waypoint behavior, conservative movement settings, event names, tests, and limitations.

### Autonomous block actions milestone

**Prototype implemented; local regression tests and live field validation pending.**

- Added a registry-backed catalog of common overworld wood families, common stone variants, basic terrain blocks, and selected ground-cover blocks.
- Added bounded resource decisions: seek nearby raw wood when wood inventory is low, seek stone only when a compatible pickaxe is available, and seek terrain materials when their inventory category is low.
- Added optional route-marker placement when the agent has traveled far enough and has a surplus stack of common building blocks.
- Added protected utility-block exclusions, support-block protection, tool compatibility checks, hostile interruption for active digging, and world-state verification for both breaking and placement.
- Automatic selection intentionally does not dismantle structural components such as buttons, doors, trapdoors, pressure plates, signs, stairs, fences, or slabs without a future goal-specific intent. The catalog knows these blocks, but the initial selector focuses on resource gathering.
- A verified break now triggers one bounded approach attempt toward a nearby dropped-item entity; the pickup result is checked using Mineflayer's collection event and inventory changes. Long-range item collection and learned target selection remain future milestones. The selector is a hand-authored rule set, not a learned policy.

See [docs/AUTONOMOUS_BLOCK_ACTIONS.md](docs/AUTONOMOUS_BLOCK_ACTIONS.md) for enablement, behavior, limits, events, and acceptance tests.


### General curiosity, inventory, and crafting milestone

**Prototype implemented on a feature branch; local regression tests and live field validation pending.**

- Added persistent novelty memory for visited 16×16 regions, newly seen nearby block types, nearby entity types, and recurring local environment patterns.
- Replaced the fixed four-direction waypoint choice with a goal-provider interface. In \`curious\` mode, the curiosity module selects among eight compass directions using prior region visits and direction history.
- Added complete 46-slot inventory snapshots: crafting output, four crafting-grid slots, four armor slots, 27 main-inventory slots, nine hotbar slots, and offhand.
- Added version-aware recipe discovery through Mineflayer's current registry and recipe lookup. Successful crafts are verified against inventory changes and recorded in local crafting memory.
- Added bounded table placement and safe crafting output filtering. Combat equipment and armor are not selected as crafting goals.
- The current 12-feature neural ActorCritic does not encode the complete inventory or local novelty details. These features currently drive symbolic body-side controllers and are included in persisted observations; a future model-input experiment is required before claiming learned curiosity or learned crafting.

See [docs/CURIOSITY_AND_CRAFTING.md](docs/CURIOSITY_AND_CRAFTING.md) for mode enablement, slot mapping, timings, event records, tests, and limitations.

### MINEBRAIN v0.3 — Independent Agency and Learning milestone

**Feature-branch implementation added; automated checks and live field validation pending.**

- Added an interactive PowerShell command console for bounded explore, pause/resume, status, resource-gathering, crafting, eating, and investigation requests.
- Added one-shot A* targets so gather commands can route to a nearby resource without the regular waypoint planner immediately replacing the requested destination.
- Added a conservative hunger fallback that eats known inventory food at very low hunger and reports when no food is available.
- Added a bounded `find food` command for visible ripe sweet-berry bushes. It activates the bush, attempts nearby drop pickup, and verifies that food inventory increased. Other crop and food-source foraging remain future work.
- Expanded Mineflayer interaction adapters for generic workstations, furnace-family windows, anvils, enchanting tables, and safe world-block activations. Dedicated workstation strategies and live compatibility tests remain required.
- Increased the bounded post-break dropped-item scan and added repeatable manual gathering commands with inventory targets.
- Added neural-policy-only task outcome shaping for selected gathering, crafting, eating, investigation, and interaction actions. User and symbolic-scheduler commands are not used as neural policy rewards.
- Extended run evaluation to report neural action success/failure totals and notable world outcomes.
- Corrected curiosity experiment bookkeeping: a successful probe is not automatically an answer; route-arrival observations are recorded as evidence, and three successful samples can mark a question `evidence_ready` without inventing a causal explanation.

This milestone does **not** claim that MINEBRAIN has learned all these skills. Its crafting/resource selectors remain partly symbolic, task shaping is preliminary, and the expanded adapters still need local Minecraft 1.21.11 validation. Multi-agent independence and knowledge sharing remain later roadmap phases.

---

### Movement control and recovery milestone

**Implemented in the current v0.3.1 draft; automated and live validation pending.**

- A priority-based movement authority makes pathfinder, neural-policy, and safety-override ownership explicit. Stale action timers cannot release a newer movement lease.
- The navigator detects sustained lack of player movement, retries the current destination, and escalates to a bounded parkour/sprint profile without enabling digging or unsafe drops.
- A* no-path and timeout results receive the same bounded recovery attempts before navigation relinquishes control.
- When a policy-selected attack succeeds, MINEBRAIN keeps its selected weapon equipped and retains a short combat-engagement state. Ordinary proximity evasion no longer interrupts an active engagement, while critical safety conditions can still force retreat.
- If local safety probes find no usable direction, MINEBRAIN performs a short jump probe and reassesses instead of silently idling.

See [docs/MOVEMENT_CONTROL_AND_RECOVERY.md](docs/MOVEMENT_CONTROL_AND_RECOVERY.md) for priorities, thresholds, event names, safety limits, and the live validation checklist.

## Phase 3 — Untrained exploration baseline

**Objective:** Establish what an untrained agent does before trying to improve it.

### Build
- A small PyTorch policy network.
- A compact action space built from primitive controls.
- A stochastic/untrained policy mode.
- A reproducible random-action baseline.
- Metrics for movement, collisions, time alive, distance travelled, deaths, and action distribution.

### Important distinction
An untrained network or random policy does not automatically understand Minecraft. It is a baseline, not evidence of learning. It may wander, become stuck, or die quickly. We preserve those results rather than hardcoding survival behavior.

### Tests
- Run repeated trials with recorded seeds and configurations.
- Check that identical saved configurations can reproduce comparable setup conditions.
- Confirm that no hidden scripted survival rules are influencing the baseline.

### Exit gate
We can run, record, replay, and compare baseline behavior.

---

## Phase 4 — Persistent memory

**Objective:** Save an agent's experiences automatically and restore them after a restart.

### Build
- Per-agent identity and configuration.
- SQLite event log.
- Experience/replay records containing observation, action, outcome, and next observation.
- Memory schema versioning and migrations.
- Periodic commits and clean shutdown handling.
- Separate PyTorch checkpoints for learned weights and optimizer state.
- Experiment metadata linking runs to their agent, world, seed, configuration, and checkpoint.

### Memory categories
- **Episodic:** ordered events and interaction experiences.
- **Spatial:** places and environmental features that were actually discovered.
- **Replay:** transitions that a learning algorithm may sample later.
- **Model state:** neural weights and training state, stored separately from event memory.

### Tests
- Restart during and after a run.
- Recover earlier events and checkpoints.
- Detect incomplete or incompatible records.
- Verify one agent cannot accidentally load another agent's data.

### Exit gate
Memory persists automatically and can be restored without silently mixing it with model training state.

---

## Phase 5 — Learning experiments

**Objective:** Determine whether recorded experience can improve the agent's behavior.

### Research and build
- Compare suitable reinforcement-learning approaches for the chosen action space.
- Define one explicit reward/objective per experiment.
- Implement training from collected transitions.
- Track training steps, reward curves, losses, evaluation metrics, and checkpoints.
- Compare trained policies against the Phase 3 baseline.
- Preserve a fixed evaluation set of world seeds/configurations.


### Fast-track learning implementation

**Implementation added:** The first PPO experiment uses a spatial-novelty objective, position-aware schema-v2 inputs, completed transitions in SQLite, PPO/GAE updates, a preserved untrained baseline checkpoint, a separate trained checkpoint with optimizer state, and persisted update metrics. A clean run end finalizes the outstanding transition and trains a smaller batch when at least eight samples are available.

**Status:** Code and automated tests added; the v0.3 feature branch adds bounded action-outcome rewards and per-run outcome counts. Local test suite and live training run still need verification. No learning-performance claim is made until trained and baseline policies are compared over repeated runs.

See [docs/LEARNING_EXPERIMENT.md](docs/LEARNING_EXPERIMENT.md) for the exact reward definition, PPO settings, and evaluation procedure.

### Guardrails for valid conclusions
- Memory storage alone is not learning.
- A higher reward does not necessarily mean better survival or more interesting behavior.
- Report the reward definition and all changes to it.
- Compare against random and untrained baselines.
- Keep evaluation runs separate from training runs where possible.

### Exit gate
At least one learning experiment is reproducible and demonstrates a measured change against the baseline, whether positive or negative.

---

## Phase 6 — First integrated prototype

**Objective:** Combine the body, senses, policy, memory, and learning loop into one long-running experiment.

### Build
- A run manager to start and stop experiments.
- Automatic event and experience recording.
- Death and respawn continuity.
- Checkpoint recovery.
- Console monitoring first; a lightweight dashboard if performance allows.
- Run summaries and replay tooling.

### Acceptance criteria
- One AI-controlled player runs in a normal survival world.
- It chooses actions through the neural policy.
- It can die and respawn without losing its agent identity.
- Experiences are saved automatically.
- The brain and memories survive a full restart.
- Runs can be compared against baseline metrics.
- No manual intervention is required during the defined autonomous test window.

**Prototype complete:** when the above engineering criteria pass. The agent does not have to survive the first night.

---

## Phase 7 — Multiple independent agents

**Objective:** Run several agents in one world while preserving individual identity and learning state.

### Research first
- Compare multiple authenticated Mineflayer clients with server-side agent entities.
- Investigate Fabric FakePlayer as a possible server-side alternative, including its behavioral differences from a true network client.
- Measure CPU, memory, server tick rate, and observation throughput.
- Establish a fair scheduling strategy so agents do not starve one another of compute.

### Build
- Multi-agent manager.
- Independent memory stores and checkpoints.
- Shared world observations only through each agent's permitted sensors.
- Per-agent run statistics and comparison tools.

### Exit gate
Multiple agents can operate without data leakage between identities, and the system records each agent's independent experience.

---

## Phase 8 — Knowledge-sharing experiments

**Objective:** Study whether agents benefit from selected knowledge transferred by other agents.

### Experiments
- No-sharing control group.
- Shared event summaries.
- Shared spatial discoveries.
- Shared learned representations or policy initialization.
- Measure transfer benefit and negative transfer.

### Exit gate
Knowledge transfer can be turned on/off per experiment and its effects can be measured against independent-agent controls.

---

## Phase 9 — Advanced architecture research

**Objective:** Compare more ambitious models only after the initial system provides reliable data.

### Candidate research areas
- Recurrent networks for temporal context.
- Attention-based policies.
- Hierarchical action selection.
- Learned world representations and world models.
- Curiosity/novelty objectives.
- Multi-agent learning.
- Different memory retrieval strategies.

### Exit gate
Each architecture experiment has a hypothesis, baseline, controlled settings, results, and a documented conclusion. No architecture is adopted just because it is fashionable.

---

## Phase completion rule

A phase is complete only after:
1. Its research questions and alternatives are documented.
2. Its requirements and interfaces are defined.
3. Its implementation is present.
4. Tests pass or failures are clearly documented.
5. Results and limitations are recorded.
6. A phase audit checks every acceptance criterion.

A failed experiment is still a valid result when it is reproducible and honestly documented.
