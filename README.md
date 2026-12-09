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
- `docs/LOCAL_SERVER_SETUP.md` — local, authenticated Minecraft 1.21.11 server setup and verification.

## Current status

**Phase 0: research and architecture — local Java 21, Node.js 24.20.0, Python 3.14.6, npm 11.19.0, PyTorch 2.15.0+cpu, and NumPy 2.5.5 verified. Mineflayer 4.39.0 loads successfully; a UUID 11.1.1 npm override reduced `npm audit` to zero reported vulnerabilities, and the dependency modules load. Mineflayer 4.39.0 and its dependency modules were committed with package-lock; the local UUID 11.1.1 override is recorded and `npm audit` reports zero vulnerabilities. The official Minecraft 1.21.11 server JAR passed SHA-256 verification. The user accepted the EULA and the server reached `Done` in Survival mode, generating the `world` level. After configuration, the server successfully bound to `127.0.0.1:25565` and reached `Done (0.626s)!`; it later paused while empty according to the configured 60-second empty-server pause. Java-client and Mineflayer authentication tests remain pending.**

No credentials, Microsoft authentication tokens, personal world saves, or private runtime data belong in this repository.
