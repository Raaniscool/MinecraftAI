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
| Local bridge | TCP + JSON Lines on 127.0.0.1 | Small, debuggable protocol using built-in networking APIs |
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
- `docs/LEARNING_EXPERIMENT.md` — reward design, PPO settings, checkpoint separation, and evaluation steps.
- `docs/AUTONOMOUS_BLOCK_ACTIONS.md` — common-block catalog, autonomous resource selection, marker placement, limits, and tests.
- `docs/CURIOSITY_AND_CRAFTING.md` — experimental symbolic exploration/crafting systems and their limitations.
- `docs/INTERACTABILITY.md` — neural inventory/container actions, observation schema, support matrix, validation, and next steps.
- `src/interactability.js` and `src/interaction_action_adapter.js` — bounded block/window observations and verified Mineflayer interaction calls.
- `brain/actions.py`, `brain/encoder.py`, `brain/model.py`, and `brain/agent.py` — neural action vocabulary, affordance masks, structured observation encoder, and conditional action-parameter heads.
- `brain/ppo.py` and `brain/rewards.py` — PPO trainer and the current spatial exploration objective.
- `memory/` — SQLite memory schema, recorder, and inspection utility.
- `tests/` and `tests_python/` — JavaScript body-adapter tests and Python neural/memory tests.
- `memory/` — SQLite memory schema, recorder, and inspection utility.

## Fast-track first prototype

The first integrated prototype is being built as a vertical slice rather than waiting for every phase to finish in strict order. The current implementation adds a CPU ActorCritic policy, a local two-way Node/Python bridge, allowlisted primitive movement, SQLite decision recording, and a separate initial model checkpoint. See [Fast-track prototype instructions](docs/FAST_TRACK_PROTOTYPE.md) for setup and tests.

The first version now includes a PPO learning path. The original v1 untrained checkpoint is preserved, a new schema-v2 baseline is stored separately, and PPO writes trained weights/optimizer state to its own checkpoint. The objective rewards new 4×4 horizontal world cells, with small step and damage costs. This tests a narrow exploration behavior; it does not establish general Minecraft competence.

## Current status

**Research and local setup:** Java 21, Node.js 24.20.0, Python 3.14.6, npm 11.19.0, PyTorch 2.15.0+cpu, and NumPy 2.5.5 were verified in the local development environment. Mineflayer 4.39.0 passed module-load checks and the project dependency audit reported zero vulnerabilities after the documented UUID override. The official Minecraft 1.21.11 server JAR passed SHA-256 verification. The local server is configured on loopback for development.

**Body and sensors:** The Mineflayer player successfully connected, spawned, died, respawned, and produced structured observations. Position, health, hunger, block-below, and nearby-entity detection were smoke-tested. Nearby player detection and disappearance were both observed.

**Persistent memory:** The Python/SQLite recorder saves observations, events, decisions, transitions, and training updates. The current branch advances the database schema to version 4, adding action-parameter records while migrating earlier databases in place.

**Neural interaction policy:** The current branch adds observation schema v3 (465 numeric features), a 15-action ActorCritic, conditional neural parameter heads, dynamic affordance masks, parameter-aware PPO transitions, and versioned v3 checkpoints that preserve the earlier v2 files. The live movement loop was verified in an earlier prototype; this expanded interaction policy still needs CI and a live Minecraft field test.

**Learning experiment:** Added spatial novelty rewards, completed transition persistence, PPO with GAE, a separate trained checkpoint with optimizer state, training metrics, a baseline-only mode, and tests for the learning pipeline. The PPO implementation must still pass the user's local tests and be observed in a live training run before learning performance is considered verified.

**Autonomous block actions:** Added an opt-in Node-side block catalog and bounded controller. It can choose nearby common resource blocks based on low inventory categories, use a compatible tool for stone, and place a route marker when it has surplus building blocks and has traveled far enough. Multi-step gathering routes and learned target selection are still not implemented. See [autonomous block actions](docs/AUTONOMOUS_BLOCK_ACTIONS.md).

**General curiosity and world controls:** The opt-in `curious` mode remembers newly seen blocks, entities, items, and environment patterns as questions, then schedules bounded investigations when it has a safe way to test them. The version-5 policy adds actions for block activation, peaceful entity interaction, defensive attacks against hostile Minecraft mobs only, crafting requests, resource gathering, eating, and investigation. These are available actions, not skills the policy has already mastered; its current PPO reward still focuses on spatial exploration. See [general curiosity, inventory, crafting, and controls](docs/CURIOSITY_AND_CRAFTING.md).

No credentials, Microsoft authentication tokens, personal world saves, or private runtime data belong in this repository.
