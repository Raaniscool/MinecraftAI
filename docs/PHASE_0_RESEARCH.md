# Phase 0 Research: Technology and Feasibility

**Research date:** 2026-12-07  
**Project:** MinecraftAI  
**Status:** Research draft completed; Java, Node.js, Python, and repository checks have been confirmed on the user's Windows PC. PyTorch installation and Minecraft server/client smoke tests remain.

## Executive conclusion

The first prototype should use a **Minecraft Java Edition server + Mineflayer player client + local Python/PyTorch brain**.

This is the lowest-risk way to get a genuine network-connected player into a world without first writing our own client protocol or a large custom player implementation. Mineflayer already handles Minecraft protocol details, physics, movement, block and entity tracking, inventory, digging, building, and interaction. Python remains the owner of the learning policy and memory system.

The first target is **Minecraft Java Edition 1.21.11**, with **Node.js 24 LTS**, **Python 3.14**, and a **CPU-only PyTorch installation**. These are initial pins for a reproducible prototype, not a claim that they are the newest possible versions. We will verify the local machine and complete a connection smoke test before locking dependency versions.

A Fabric mod is not required for the first version. It remains a possible future sensor or server-side experiment.

---

## 1. Research area: How should the AI get a player body?

### Option A — Mineflayer client

Mineflayer is a JavaScript API for connecting a bot to a Minecraft Java server. Its project documentation lists support for Minecraft 1.21.11 and 26.1, and describes entity/block tracking, physics and movement, inventory, crafting, digging, building, and interaction. It requires Node.js 18 or later. Its Microsoft authentication flow uses a browser sign-in and caches authentication tokens locally. It also documents an optional Prismarine Viewer to watch the bot.

**Strengths**
- The agent joins as a normal protocol-connected player.
- Existing movement, physics, inventory, digging, and interaction support.
- We do not have to reimplement Minecraft's network protocol.
- We can observe the bot through Prismarine Viewer without launching a second Minecraft client.
- The adapter can remain separate from Python and the neural network.

**Limitations**
- It is a JavaScript runtime in addition to Python.
- It does not automatically provide a human-like visual field; the adapter must define a bounded observation model.
- An authenticated multiplayer server requires normal Microsoft authentication. The first experiment should use a legitimate sign-in and must not store credentials or cached tokens in the repository.
- Multiple authenticated players may require additional game accounts. Multi-agent account strategy is deferred to Phase 7.

**Assessment:** Best first body for a single agent because the desired behavior is that of a real connected Minecraft player.

Source: https://github.com/PrismarineJS/mineflayer

### Option B — Fabric FakePlayer

Fabric API documents `FakePlayer` as a `ServerPlayer` that is not a human player. It is designed for automated player actions such as placing blocks. Fabric says it tries to behave like a regular `ServerPlayer` to a reasonable extent, while noting that some edge cases and gameplay considerations may treat it differently.

**Strengths**
- Server-side Java implementation.
- Can be useful for controlled automated actions and possibly multi-agent simulation.
- No separate network client process is required.

**Limitations**
- It is explicitly not a human/network player.
- The behavior is only player-like to a reasonable extent.
- We would need to implement and validate movement, lifecycle, replication to observers, and interaction behavior for our use case.

**Assessment:** Keep it as a future alternative for server-side agent experiments, not the first body.

Source: https://maven.fabricmc.net/docs/fabric-api-0.143.11%2B26.1/net/fabricmc/fabric/api/entity/FakePlayer.html

### Decision

Use Mineflayer for the initial single-agent body. Do not add a Fabric dependency unless Phase 1/2 tests prove that Mineflayer cannot expose or perform something essential.

---

## 2. Research area: Minecraft version compatibility

Mineflayer's current project README lists 1.21.11 among its supported versions. Fabric's version-specific 1.21.11 setup guide specifies JDK 21 for mod development.

### Initial target
- **Edition:** Java Edition.
- **Game/server:** 1.21.11.
- **Java:** 21 or a compatible supported runtime for this game version.
- **Server:** Local dedicated server for repeatable experiments.
- **Bedrock:** Out of scope for the first prototype. It uses a different protocol path and would add complexity before the Java agent is proven.

### Why not chase the newest version immediately?

A reproducible experiment needs a known-compatible game version, not necessarily the newest release. Mineflayer's documented support list gives us a specific version target. Later upgrades must pass the same connection and action tests.

Sources:
- https://github.com/PrismarineJS/mineflayer
- https://github.com/FabricMC/fabric-docs/blob/main/versions/1.21.11/develop/getting-started/setting-up.md

---

## 3. Research area: Runtime and neural-network feasibility

### Node.js body adapter

Mineflayer documents Node.js 18 or later. Node.js 24 is selected as the conservative supported LTS runtime for the first prototype. Node.js 26 is also in LTS, but we do not need to adopt a new major runtime during the initial integration.

Sources:
- https://github.com/PrismarineJS/mineflayer
- https://github.com/nodejs/Release

### Python brain

Use the installed Python 3.14.6 and install the stable PyTorch Windows CPU build. The current PyTorch Windows installation documentation lists Python 3.10 through 3.14 as supported, so there is no reason to downgrade this machine's Python before testing the official CPU wheel.

We should not hardcode a CUDA installation or assume a dedicated NVIDIA GPU. The first models will be small and CPU-friendly. Verify the actual install in an isolated project virtual environment during Phase 0.

Source: https://pytorch.org/get-started/locally/

### Initial model strategy

Do not start with a large language model or image model. The first brain should be a compact neural policy that accepts structured observations and outputs a constrained action choice. A small multilayer perceptron is a baseline; recurrent memory can be evaluated later after the observation/action loop is stable.

This is an engineering starting point, not a claim that a small MLP is the final or best architecture.

---

## 4. Research area: Communication between the game and brain

The body and brain run as separate processes:

- Node.js runs Mineflayer and owns the Minecraft connection.
- Python owns the policy, training, and memory.
- The processes communicate only through a local bridge.

### Selected protocol

Use TCP with newline-delimited JSON messages (JSON Lines), bound to loopback address `127.0.0.1`.

Reasons:
- No external service is required.
- Both runtimes provide built-in TCP networking.
- Messages are human-readable during early debugging.
- We can add message types, schema versions, sequence numbers, and strict payload limits.
- A local-only bridge reduces accidental network exposure.

### Reliability requirements
- Every message has a type, protocol version, agent ID, and sequence number.
- Reject malformed messages and unsupported schema versions.
- Bound action duration and payload size.
- Add heartbeat/timeouts and clean disconnect behavior.
- Never execute arbitrary code or shell commands received over the bridge.
- Keep the bridge bound to localhost; do not expose it to the LAN or public internet.

---

## 5. Research area: Observations and the "no hidden intelligence" rule

The AI needs enough information to act, but the adapter must not quietly solve the game for it.

### Initial observations
- Player position and orientation.
- Health, food, and on-ground state.
- Held item and inventory contents.
- A bounded neighborhood of block identifiers and relative positions.
- Nearby/visible entity identifiers and relative positions.
- Events such as damage, inventory changes, block changes, death, and respawn.

### Observation boundaries
- Do not send a full world map.
- Do not send a complete list of entities through walls or outside the declared sensor range.
- Do not send recipe lookup tables, wiki descriptions, or pre-labelled survival advice.
- Avoid high-level observations such as "safe shelter nearby" or "night is dangerous."
- Prefer numeric/versioned registry identifiers for block, item, and entity categories; keep human-readable labels in logs and tools, not necessarily in the policy input.
- Record the observation boundary in each experiment configuration.

The first version can use structured game state rather than raw screenshots. Visual perception can be a later independent research track.

---

## 6. Research area: Persistent memory and learning

Python's standard library includes `sqlite3`, which opens a disk-backed SQLite database without needing a separate database server process. This is appropriate for the first local, single-agent experiment.

Source: https://docs.python.org/3.12/library/sqlite3.html

### Keep these data types separate

1. **Event memory:** spawn, damage, death, respawn, inventory change, block interaction, and other timestamped events.
2. **Experience/replay memory:** observation, chosen action, result, and next observation.
3. **Spatial discoveries:** places or features the agent actually observed, with the sensor/experiment provenance.
4. **Model checkpoints:** neural weights and, when relevant, optimizer/training state.

A stored experience is not automatically a learned skill. The neural policy only changes when a training algorithm uses data and an explicit learning signal. Phase 3 measures an untrained/random baseline; Phase 5 tests real learning against it. The reward or objective must be documented per experiment.

### Persistence requirements
- Save important events immediately or in small transactions.
- Flush buffered data on clean shutdown.
- Use versioned records and schema migrations.
- Periodically checkpoint model state.
- Keep local runtime data out of Git.
- Back up or safely rotate large replay data so long runs do not grow without bounds.

---

## 7. Research area: Observability

Use console logs and structured run summaries first. Prismarine Viewer is an optional way to watch the Mineflayer bot; the Mineflayer README documents it and gives a viewer example.

A richer dashboard is deferred until the core loop works. It should display actual measured values, not invent summaries such as "the AI is becoming curious."

Initial metrics:
- Session duration and ticks observed.
- Distance travelled.
- Action counts and action distribution.
- Block interactions.
- Inventory changes.
- Damage events, deaths, and respawns.
- Idle/stuck time.
- Memory records written.
- Model checkpoint and training-step IDs.
- Server tick performance and process memory.

Source: https://github.com/PrismarineJS/mineflayer

---

## 8. Hardware and scope constraints

The first build targets a modest Windows PC, so we will:
- Run one Minecraft server and one agent.
- Start with low observation frequency and bounded neighborhood sizes.
- Use small CPU-friendly neural models.
- Avoid raw video/screenshot inference in the first prototype.
- Keep logs compact and sample high-frequency state rather than writing every game tick to SQLite.
- Measure RAM and CPU usage at every phase.
- Defer multiple agents until the single-agent loop is stable.

No hardware performance claim is considered proven until we run a local benchmark.

---

## 9. Final Phase 0 technology decision

| Area | Decision |
|---|---|
| Game | Minecraft Java Edition 1.21.11 |
| Server | Local dedicated server |
| Player body | Mineflayer authenticated network client |
| Body runtime | Node.js 24 LTS |
| Brain | Python 3.14 + PyTorch CPU |
| Bridge | Loopback TCP + JSON Lines |
| Memory | Python `sqlite3` database |
| Model state | Separate PyTorch checkpoints |
| Visualization | Optional Prismarine Viewer; console metrics first |
| Fabric | Deferred unless a tested capability gap requires it |
| Bedrock | Deferred |
| Initial agent count | One |

## 10. Reported local environment snapshot (2026-12-07)

Values reported by the user from the Windows PowerShell environment:
- Node.js: v24.20.0 (satisfies Mineflayer's documented Node.js 18+ requirement).
- npm: 11.19.0.
- Python: 3.14.6; project-local `.venv` created.
- PyTorch: 2.15.0+cpu installed in `.venv`; import, CPU matrix multiplication, and tensor-to-NumPy conversion tests passed.
- NumPy: 2.5.5 installed in `.venv`; import and tensor conversion passed without warnings.
- Java: Eclipse Temurin JDK 21.0.13.1 installed and verified (`java` and `javac` both resolve in a fresh PowerShell window).
- Repository: cloned successfully; the initial clone was clean and synchronized. Local Node/Python manifests are now being prepared for the first project commit.

## 10A. Mineflayer and dependency audit results

Reported from the user's Windows PowerShell environment:
- Mineflayer: 4.39.0 installed exactly; `require('mineflayer')` succeeds and `createBot` is a function.
- `npm ls`: `minecraft-protocol@1.68.0`, `prismarine-auth@3.1.1`, `@azure/msal-node@2.16.3`, and `yggdrasil@1.8.0`.
- An npm override forces transitive `uuid` dependencies to 11.1.1. `npm ls uuid` showed both dependency paths resolved to 11.1.1.
- `npm audit` reported zero vulnerabilities after the override.
- A CommonJS load smoke test succeeded for Mineflayer, Minecraft Protocol, Prismarine Auth, MSAL Node, and Yggdrasil.
- Limitation: module loading is not an end-to-end authentication or Minecraft connection test. The override is a transitive compatibility intervention and must be revisited when upstream packages update.

## 11. Remaining Phase 0 verification checklist

These are local checks, not research assumptions:

- [x] Install/verify Java 21 JDK — Eclipse Temurin 21.0.13.1; `java -version` and `javac -version` verified.
- [x] Record `node --version` — v24.20.0.
- [x] Record `npm --version` — 11.19.0.
- [x] Record `python --version` — Python 3.14.6.
- [x] Confirm repository clone is synchronized and has a clean working tree.
- [x] Install CPU PyTorch 2.15.0+cpu into project `.venv`; import, CPU matrix multiplication, and tensor-to-NumPy conversion passed.
- [x] Install Mineflayer 4.39.0; `require('mineflayer')` exposes `createBot`.
- [x] Apply npm override `uuid@11.1.1`; `npm audit` reports zero vulnerabilities.
- [x] Require smoke test passed for `mineflayer`, `minecraft-protocol`, `prismarine-auth`, `@azure/msal-node`, and `yggdrasil`.
- [x] Commit `package.json` and `package-lock.json` with Mineflayer 4.39.0 and UUID 11.1.1 override; user confirmed push to `main` and clean working tree.
- [x] Confirm `npm audit` reports zero vulnerabilities after the UUID override.
- [x] Download the official Mojang 1.21.11 server JAR and verify its SHA-256 checksum.
- [x] User accepted the EULA and the server completed first startup with `Done (1.860s)!`, default game type Survival, and world `world`.
- [x] Configure server bind to `127.0.0.1`, retain `online-mode=true`, and restart; user confirmed startup log `Starting Minecraft server on 127.0.0.1:25565` followed by `Done (0.626s)!`.
- [ ] Verify normal Microsoft authentication through Mineflayer.
- [ ] Confirm the bot can join, appear in-world, and be viewed.
- [ ] Verify one movement command and one interaction command.
- [ ] Verify death/respawn event handling.
- [ ] Measure baseline RAM and CPU usage.
- [ ] Pin package versions and write the Phase 1 setup instructions.

PyTorch's official Windows page lists Python 3.10–3.14 as supported, and CPU-only installation is verified locally. Mineflayer 4.39.0 and its key dependency modules load after the UUID override, but this does not yet prove that Microsoft authentication or a live Minecraft connection works. The package override is now committed in `package.json` and `package-lock.json`; recheck it after dependency updates. The user confirmed commit `4efc56e` was pushed and the working tree is clean. The server JAR checksum is verified and the EULA was accepted by the user; the server completed initial startup. The user then corrected the bind to `127.0.0.1`; the server startup log confirmed `Starting Minecraft server on 127.0.0.1:25565` and `Done (0.626s)!`. The subsequent `Server empty for 60 seconds, pausing` message is consistent with the configured empty-server pause behavior. Java-client and Mineflayer connection smoke tests remain.
