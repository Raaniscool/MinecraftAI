# MinecraftAI

MinecraftAI is an experimental local AI research project. The goal is to place a learning agent inside a normal Minecraft Java survival world, let it act through a player body, record its experiences automatically, and study whether its behavior improves across repeated sessions.

The first milestone is deliberately small: **one AI-controlled player in one persistent Java Edition world**. Multiple agents, knowledge sharing, visual neural perception, and more ambitious architectures come later.

## Project principles

1. **Build the body and bridge before the brain.** First prove that an agent can connect, observe, act, die, respawn, and disconnect reliably.
2. **Separate the game adapter from the learning system.** Minecraft integration must not contain hidden survival intelligence.
3. **Keep observations honest.** The brain should receive only the information permitted by the experiment's sensor model. No free world map, recipe encyclopedia, or hidden-entity oracle.
4. **Separate memory from learning.** A saved experience is not automatically a learned skill. The project will measure memory retention and policy improvement separately.
5. **Start with a baseline.** Random/untrained behavior is measured before training so later improvements have something to beat.
6. **Keep the first agent lightweight.** Start with structured observations and small CPU-friendly networks, not a large vision model or hosted LLM.
7. **Preserve each agent's identity and data.** Experiences, checkpoints, and experiment metadata are saved independently.
8. **Make experiments reproducible.** Record software versions, world seed, configuration, model checkpoint, and experiment settings.

## Proposed initial stack

| Layer | Initial choice | Reason |
|---|---|---|
| Game edition | Minecraft Java Edition | Best-supported target for the first player-agent adapter |
| Initial game version | 1.21.11 | Listed as supported by Mineflayer and has a mature Java 21 toolchain |
| Player body | Mineflayer | Connects as a real protocol player and supplies movement, physics, world, inventory, and interaction APIs |
| Runtime for body | Node.js 24 LTS | Mature supported LTS line; Mineflayer documents Node.js 18+ |
| Brain and learning | Python 3.14 + PyTorch CPU | Local neural-network experiments without requiring CUDA |
| Local bridge | TCP + JSON Lines on 127.0.0.1 | Small, debuggable protocol with per-record acknowledgements and bounded pending state |
| Persistent experience | SQLite | One local database file; no separate database server |
| Model checkpoints | PyTorch state dictionaries | Keep learned weights separate from recorded experiences |
| Observation viewer | Prismarine Viewer, optional | Lets us watch the bot without needing a second Minecraft client |

Version choices are provisional until the Phase 1 compatibility smoke test. See [Phase 0 research](docs/PHASE_0_RESEARCH.md) and [architecture](docs/ARCHITECTURE.md).

## Initial architecture

```text
Minecraft Java server
        |
        | authenticated player connection
        v
Mineflayer body adapter (Node.js)
        |
        | local TCP / JSON Lines
        v
Python brain (PyTorch)
        |
        +----> SQLite experience and event memory
        |
        +----> model checkpoints
```

A future Fabric server mod may add server-side telemetry or specialized experiments. It is not a dependency of the first prototype.

## Roadmap

| Phase | Name | Main result |
|---|---|---|
| 0 | Research and architecture | Documented technology choices, message contract, experiments, and acceptance criteria |
| 1 | Player body and bridge | One authenticated player joins a local world and responds to commands from Python |
| 2 | Sensory system | Versioned, bounded observations of the player's environment |
| 3 | Untrained exploration baseline | A small untrained/stochastic policy controls the player; behavior is measured |
| 4 | Persistent memory | Events, experiences, agent identity, and model checkpoints survive restarts |
| 5 | Learning experiments | A defined learning signal and algorithm are tested against the baseline |
| 6 | First integrated prototype | Long-running survival experiment with automatic memory, respawning, and monitoring |
| 7 | Multiple individuals | Several independently controlled agents with separate data |
| 8 | Knowledge-sharing experiments | Controlled transfer of selected knowledge between agents |
| 9 | Advanced architectures | Recurrent, hierarchical, world-model, and other approaches are compared |

Every phase receives its own research, implementation, test plan, results, and audit. A phase is not complete just because code exists; its acceptance criteria must pass.

## First prototype acceptance criteria

The first prototype is considered operational when it can:

- Start a local Minecraft Java server and connect one AI-controlled player.
- Stream versioned observations from the game to the Python brain.
- Accept bounded player actions from Python.
- Record spawn, observation/action transitions, important world events, death, and respawn.
- Save agent memory and neural checkpoints automatically.
- Stop and restart without losing previously committed experience.
- Run a documented experiment and produce metrics that can be compared with a baseline.

The first prototype does **not** need to survive the first night, craft tools, or defeat the Ender Dragon. Dying is a valid outcome; reliable observation, action, logging, and persistence are the first engineering goals.

## Repository map

- `ROADMAP.md` — phases, deliverables, and gates.
- `docs/PHASE_0_RESEARCH.md` — research areas, evidence, and conclusions.
- `docs/ARCHITECTURE.md` — component boundaries and protocol design.
- `docs/DECISIONS.md` — architecture decision records and alternatives.
- `docs/LOCAL_SERVER_SETUP.md` — local Minecraft 1.21.11 server setup and verification.
- `docs/FAST_TRACK_PROTOTYPE.md` — run and test the first neural-control prototype.
- `docs/MOVEMENT_CONTROL_AND_RECOVERY.md` — neural movement authority, explicit-destination pathfinding, and terrain sensing.
- `docs/HIERARCHICAL_MEMORY.md` — working, episodic, semantic, and procedural memory, compact consolidation, and v5-to-v6 migration.
- `docs/EPISODIC_CONSOLIDATION.md` — read-only episode ranking, context-diverse consolidation, compact cluster recall, safety guarantees, and limitations.
- `docs/WORLD_MODEL_AND_MOTIVATION.md` — one-step observational outcome forecasts, homeostatic need signals, context novelty, learning progress, and current limits.
- `docs/WORLD_MODEL_EVALUATION.md` — read-only chronological predictive evaluation against a global baseline, including override exclusions and interpretation limits.
- `docs/COGNITIVE_STATE_PERSISTENCE.md` — versioned per-agent SQLite snapshots for predictor and motivation state, with optimistic revision checks.
- `docs/SEMANTIC_ASSOCIATION_MEMORY.md` — evidence-qualified co-occurrence links between entity, item, block, biome, and dimension concepts.
- `docs/MULTI_AGENT_MEMORY_TRANSFER.md` — provenance-preserving export/import of context summaries and semantic concept associations in separate tables.
- `docs/MAJOR_UPDATE_WORKFLOW.md` — read-only preview and explicit opt-in episodic/semantic consolidation command.
- `docs/MAJOR_UPDATE_STATUS.md` — verified local features versus standalone research-branch additions and remaining integration work.
- `docs/LEARNING_EXPERIMENT.md` — reward design, PPO settings, checkpoint separation, and evaluation steps.
- `docs/AUTONOMOUS_BLOCK_ACTIONS.md` — resource perception, neural-selected block actions, explicit manual commands, limits, and tests.
- `docs/CURIOSITY_AND_CRAFTING.md` — curiosity, crafting, entity interaction, policy authority, and current limitations.
- `docs/INTERACTABILITY.md` — neural inventory/container actions, observation schema, support matrix, validation, and next steps.
- `docs/NEURAL_POLICY_AUTHORITY.md` — decision boundaries, capabilities, removed scripted selectors, and validation standards.
- `docs/COGNITIVE_ARCHITECTURE_RESEARCH.md` — audit of the current policy, memory, world model, and a staged recurrent/model-based planning research plan.
- `docs/PROBLEM_SOLVING_BENCHMARK.md` — reproducible obstacle-solving, transfer, and learning evaluation protocol.
- `docs/PROBLEM_SOLVING_BENCHMARK_USAGE.md` — quickstart for analyzing diagnostic ZIPs and keeping evaluator labels separate.
- `src/interactability.js` and `src/interaction_action_adapter.js` — bounded block/window observations and verified Mineflayer interaction calls.
- `brain/actions.py`, `brain/encoder.py`, `brain/model.py`, and `brain/agent.py` — neural action vocabulary, affordance masks, structured observation encoder, and conditional action-parameter heads.
- `brain/ppo.py` and `brain/rewards.py` — PPO trainer and the current spatial exploration objective.
- `memory/` — SQLite memory schema, recorder, and inspection utility.
- `tests/` and `tests_python/` — JavaScript body-adapter tests and Python neural/memory tests.

## Diagnostic exports

The body and brain already persist complete observations, events, policy decisions, transitions, and PPO update metrics in SQLite. To package one run for review without copying terminal output, use:

~~~powershell
.\tools\export-diagnostics.ps1
~~~

For an isolated test database, pass -DatabasePath "data\movement-trials\perception-test.sqlite3". The exporter creates a timestamped ZIP in diagnostics; see [diagnostic export documentation](docs/DIAGNOSTIC_EXPORT.md) for run selection and archive contents. Export is read-only and does not alter agent behavior.

To analyze an exported run, use:

~~~powershell
.\\tools\\analyze-problem-solving.ps1 -DiagnosticsZip "diagnostics\\minebrain-diagnostics-....zip"
~~~

The analyzer writes a report, decision timeline, and evaluator-annotation template. Escape labels are supplied after a trial and never enter MINEBRAIN's policy observations or rewards. See [problem-solving benchmark usage](docs/PROBLEM_SOLVING_BENCHMARK_USAGE.md).

## Fast-track first prototype

The first integrated prototype is being built as a vertical slice rather than waiting for every phase to finish in strict order. The current implementation adds a CPU ActorCritic policy, a local two-way Node/Python bridge, allowlisted primitive movement, SQLite decision recording, and a separate initial model checkpoint. See [Fast-track prototype instructions](docs/FAST_TRACK_PROTOTYPE.md) for setup and tests.

The first version now includes a PPO learning path. The original v1 untrained checkpoint is preserved, a new schema-v2 baseline is stored separately, and PPO writes trained weights/optimizer state to its own checkpoint. The objective rewards new 4×4 horizontal world cells and includes bounded costs for health loss, hunger loss, remaining in low-health/critical-hunger states, and death. These are learning signals rather than hard-coded action priorities. This tests early exploration and survival shaping; it does not establish general Minecraft competence.

## Current status

**Research and local setup:** Java 21, Node.js 24.20.0, Python 3.14.6, npm 11.19.0, PyTorch 2.15.0+cpu, and NumPy 2.5.5 were verified in the local development environment. Mineflayer 4.39.0 passed module-load checks and the project dependency audit reported zero vulnerabilities after the documented UUID override. The official Minecraft 1.21.11 server JAR passed SHA-256 verification. The local server is configured on loopback for development.

**Body and sensors:** The Mineflayer player successfully connected, spawned, died, respawned, and produced structured observations. Position, health, hunger, block-below, and nearby-entity detection were smoke-tested. Nearby player detection and disappearance were both observed.

**Persistent memory:** The Python/SQLite recorder saves observations, events, decisions, transitions, and training updates. The current branch uses database schema version 6, adding compact semantic entity associations and important-episode references while preserving existing detailed records.

**Bridge delivery:** Each sent observation or event remains pending until the brain replies after its SQLite transaction. Records rejected before sending are reported as dropped. Records accepted by the local socket but lacking an ACK at disconnect are reported separately as unacknowledged, because the server may already have committed them. The pending acknowledgement map is capped at 500 records by default to prevent unbounded buffering; old records are not replayed into a new run, so the reconnect report distinguishes confirmed local drops from uncertain delivery.

**Neural interaction policy:** The current feature branch uses observation schema v9 (805 features) and a 37-action ActorCritic with conditional parameter heads, dynamic affordance masks, parameter-aware PPO transitions, and v12 checkpoints. It exposes inventory/container operations, block activation, generic non-player entity interaction and attacks, crafting, gathering, eating, curiosity-question selection, and primitive block placement. For placement, the policy chooses both a nearby empty target position and an inventory slot containing a registry-backed block item, including offhand items and some non-full blocks such as torches. Nearby entities are presented without hard-coded hostile labels; six retired hostile-summary input positions remain zero-filled so old checkpoints cannot reuse those labels. The policy receives up to eight visible resource, recipe, curiosity, and placement candidates and chooses target indices itself. The encoder also supplies generic nearby-entity type/position features, vertical position/velocity, block-below type, and per-direction terrain affordances (clear, step-up, blocked, drop, lava, or unknown). These are bounded capabilities, not skills the policy has already mastered. Live Minecraft 1.21.11 testing is still required.

**Learning experiment:** Added spatial novelty rewards, PPO/GAE, a preserved untrained baseline, a separate trained checkpoint with optimizer state, training metrics, frozen evaluation modes, and per-run metrics. Reward is based on measured exploration, health, hunger, and terminal outcomes, not fixed bonuses for action categories or successful API calls. Action outcomes remain available as evaluation telemetry. This is early reward shaping, not proof of learned survival or tool use; the trained policy still needs repeated comparison against the frozen baseline.

**Hierarchical memory:** Added a bounded 16-observation working set, a compact index of salient episodic references, persistent per-entity semantic associations, and 42 additional policy inputs: ten summary signals, including episodic recall, plus four semantic/episodic signals aligned with each of the eight nearest visible entities. MINEBRAIN learns these associations from experience rather than using a hardcoded entity-danger list. Checkpoint compatibility and migration are handled by the versioned loader in `brain/agent.py`; the current policy checkpoint format is v12. See [hierarchical memory](docs/HIERARCHICAL_MEMORY.md).

**Resource capabilities:** The block catalog now reports bounded visible resource candidates with block type, category, position, distance, and tool affordance. The neural policy selects which candidate to gather; the adapter validates and executes that exact selection. It no longer silently chooses a resource or picks up drops after a neural-selected break. Explicit user gather commands remain a separate manual control path. See [autonomous block actions](docs/AUTONOMOUS_BLOCK_ACTIONS.md).

**General curiosity and world controls:** The curiosity system remembers newly seen blocks, entities, items, and environment patterns as questions. Up to eight open questions are supplied as observation candidates, and the neural policy selects which question to attend to. Attending to a question does not launch a scripted experiment; subsequent world actions are chosen by the policy. Background block, crafting, curiosity, and automatic-eating schedulers have been removed from the normal body loop. The command console remains available for explicit manual instructions and pause/resume. See [general curiosity, inventory, crafting, and controls](docs/CURIOSITY_AND_CRAFTING.md).

No credentials, Microsoft authentication tokens, personal world saves, or private runtime data belong in this repository.
