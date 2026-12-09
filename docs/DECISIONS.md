# Architecture Decision Records

This file records decisions that affect the experiment. Decisions may be superseded, but changes must be documented with a reason and an experiment or compatibility finding where possible.

## ADR-001: Start with Minecraft Java Edition

**Status:** Accepted for first prototype  
**Decision:** Target Minecraft Java Edition 1.21.11.

**Reasoning**
- Mineflayer explicitly lists 1.21.11 in its supported version list.
- One edition/version keeps the first protocol and world-observation contract manageable.
- Bedrock uses a different protocol ecosystem and is deferred until the Java prototype works.

**Consequences**
- The first prototype does not support Bedrock.
- Game-version upgrades must pass connection, observation, and action compatibility tests.

---

## ADR-002: Use Mineflayer for the first player body

**Status:** Accepted for first prototype  
**Decision:** Use Mineflayer as an authenticated network client connecting to the local Java server.

**Reasoning**
- The experiment specifically wants a normal player body in the world.
- Mineflayer already implements the Minecraft client protocol and exposes player movement, physics, world data, inventory, digging, building, and interaction.
- It avoids writing and maintaining a Minecraft protocol client ourselves.

**Alternatives considered**
- **Fabric FakePlayer:** A server-side `ServerPlayer` that is not a human player and only behaves like a regular player to a reasonable extent. Keep as a future option for server-side/multi-agent experiments.
- **Custom Fabric player implementation:** Too much game-specific implementation and maintenance before we have proven the learning system.

**Consequences**
- The first body adapter runs on Node.js.
- Use normal Microsoft authentication; do not disable authentication or put credentials/tokens in the repository.
- The same account should be observed through a viewer while it is controlling the bot, rather than launching a second Minecraft client for that same account.
- A future Fabric addon is allowed if a measured telemetry/action gap justifies it.

---

## ADR-003: Use a separate Python brain

**Status:** Accepted for first prototype  
**Decision:** Run the learning system in Python with PyTorch.

**Reasoning**
- Python/PyTorch supports rapid neural-network experiments.
- The brain can evolve independently from the Minecraft adapter.
- The first architecture can use CPU-only execution.

**Consequences**
- Node.js owns game communication and low-level player controls.
- Python owns observation encoding, policy inference, learning, and memory.
- No hosted LLM or cloud inference is required for the first prototype.

---

## ADR-004: Use Node.js 24 LTS for the body adapter

**Status:** Provisional  
**Decision:** Target Node.js 24.x for Phase 1.

**Reasoning**
- Mineflayer documents Node.js 18 or later.
- Node.js 24 remains a supported LTS line and is a conservative runtime choice for the initial integration.
- We do not need the newest Node features.

**Consequences**
- Verify the installed version locally.
- Pin the exact runtime in project setup instructions after the smoke test.
- Re-evaluate if a dependency requires another supported runtime.

---

## ADR-005: Use Python 3.14 and CPU PyTorch

**Status:** Provisional  
**Decision:** Use the installed Python 3.14.6 with the official Windows CPU PyTorch build.

**Reasoning**
- The current PyTorch Windows installation documentation lists Python 3.10 through 3.14 as supported.
- CPU installation is explicitly supported.
- Python 3.14.6 is already installed on the user's machine, avoiding an unnecessary second Python installation.

**Consequences**
- No CUDA dependency in the first prototype.
- Neural models stay small until hardware benchmarks justify more.
- Verify the CPU wheel in the project's isolated virtual environment, then pin PyTorch after the local compatibility test.

---

## ADR-006: Use a local TCP JSON Lines bridge

**Status:** Accepted for first prototype  
**Decision:** Node and Python communicate over TCP bound to `127.0.0.1`, using one JSON object per newline.

**Reasoning**
- Both runtimes have built-in TCP support.
- Messages are inspectable during debugging.
- A versioned message contract is straightforward.
- It avoids a separate message broker or web service.

**Consequences**
- Validate every message.
- Include protocol version, agent ID, run ID, and sequence.
- Bound payload sizes and action durations.
- Never expose the bridge beyond loopback.

---

## ADR-007: Use SQLite for persistent experience memory

**Status:** Accepted for first prototype  
**Decision:** Use Python's standard-library `sqlite3` module for local event and experience storage.

**Reasoning**
- SQLite is disk-backed and does not require a separate database server.
- The first prototype is a local, single-agent experiment.
- We can query and audit run history without introducing external infrastructure.

**Consequences**
- Use schema versions and migrations.
- Batch high-frequency records and save important events promptly.
- Keep large runtime data and databases out of Git.

---

## ADR-008: Separate memory from learned model state

**Status:** Accepted  
**Decision:** Store event/experience memory separately from neural weights and optimizer checkpoints.

**Reasoning**
- An experience log is not itself a learned behavior.
- The project must distinguish what the agent observed from what a training algorithm changed.
- This allows a future model architecture to reuse compatible recorded experiences.

**Consequences**
- Memory records include schema and provenance.
- Model checkpoints include architecture and observation/action schema versions.
- Improvement claims require a documented training procedure and comparison baseline.

---

## ADR-009: Start with structured observations, not screenshot inference

**Status:** Accepted for first prototype  
**Decision:** The first brain receives a bounded structured observation instead of raw screenshots.

**Reasoning**
- Structured data is easier to validate and cheaper to process on a modest CPU-first machine.
- It lets us isolate learning and action-selection problems before adding visual perception.
- We can define and audit exactly what information the agent receives.

**Consequences**
- The agent does not initially learn visual perception from pixels.
- The observation schema must not leak full-world or hidden information.
- Visual perception remains a separate future experiment.

---

## ADR-010: One agent before multi-agent experiments

**Status:** Accepted  
**Decision:** Do not build multi-agent orchestration until one agent can connect, act, record, recover, and complete a controlled run.

**Reasoning**
- Multiple clients increase server load, debugging complexity, and memory isolation requirements.
- A reliable single-agent baseline is necessary for meaningful comparison.

**Consequences**
- Phase 1 through Phase 6 focus on one agent.
- Phase 7 researches separate authenticated clients versus server-side FakePlayer entities.

---

## ADR-011: Keep the baseline aimless; define learning objectives explicitly

**Status:** Accepted  
**Decision:** The first exploration baseline has no scripted survival task. Learning experiments introduce explicit, documented training signals only when testing learning.

**Reasoning**
- The project is interested in observing what an untrained policy does when placed in a survival world.
- Random/untrained exploration is useful as a baseline.
- A neural network does not improve simply because it has a memory file; training needs a learning signal and an update rule.

**Consequences**
- Do not secretly script shelter building, food gathering, or mob avoidance into the body.
- Report untrained behavior separately from trained behavior.
- Document reward definitions and compare results against a baseline.

---

## ADR-012: Pin Mineflayer and override the vulnerable transitive UUID dependency

**Status:** Accepted provisionally for the first local prototype; revalidate on dependency updates.  
**Decision:** Use exact Mineflayer version 4.39.0 and npm override `uuid` to 11.1.1 in the root project manifest.

**Reasoning**
- Mineflayer 4.39.0 installs and exposes `createBot` under the user's Node.js 24.20.0 runtime.
- The dependency tree initially included UUID 8.3.2 through MSAL Node and UUID 10.0.0 through Yggdrasil; `npm audit` reported six moderate findings.
- `npm audit fix --force` proposed replacing Mineflayer with 1.4.0, an unacceptable breaking downgrade.
- A root npm override to UUID 11.1.1 caused both dependency paths to resolve to the patched version, changed the audit result to zero vulnerabilities, and passed CommonJS require smoke tests for Mineflayer, minecraft-protocol, prismarine-auth, @azure/msal-node, and yggdrasil.

**Limitations**
- Loading modules does not prove Microsoft sign-in, token refresh, or a live Minecraft session works.
- This is a transitive dependency override. Retest authentication and inspect upstream dependency updates regularly.
- Keep `package.json` and `package-lock.json` together in version control so installs reproduce the tested tree.

**Consequences**
- Do not run `npm audit fix --force`.
- Do not remove the override without first checking whether upstream dependencies have fixed their UUID ranges.
- Before Phase 1 is considered complete, perform a real local-server connection and player-action smoke test.

---

## ADR-013: Use a local authenticated vanilla 1.21.11 server for first connection tests

**Status:** Accepted for Phase 0/1 smoke testing  
**Decision:** Run the official Mojang Minecraft Java Edition 1.21.11 server JAR in a dedicated directory outside the Git repository. Bind it to loopback (`127.0.0.1`), keep `online-mode=true`, and do not configure router port forwarding.

**Reasoning**
- The project pins Mineflayer 4.39.0 and Java Edition 1.21.11 for the first protocol compatibility target.
- A local dedicated server is more reproducible than relying on a single-player integrated server.
- Loopback-only access keeps the experimental server local to the developer's PC.
- Online authentication preserves the normal Microsoft account verification path required for a genuine authenticated player connection.

**Consequences**
- Server JAR, world saves, logs, and EULA files stay outside the repository.
- Verify the downloaded JAR using its published SHA-256 before running it.
- The user must read and personally accept the Minecraft EULA before changing `eula=false` to `eula=true`; acceptance is never automated.
- The normal Minecraft client should disconnect before the same account is used for Mineflayer, then a viewer can be used to observe the bot.
- The local server must be manually tested with the Java client before Mineflayer authentication is considered.

---

## ADR-014: Start learning with PPO and a spatial-novelty objective

**Status:** Accepted for the first controlled learning experiment; experimental settings.

**Decision:** Use a small CPU PPO implementation with generalized advantage estimation to train the ActorCritic policy toward visiting new 4×4 horizontal X/Z cells.

**Initial reward**
- +1.00 once per newly visited 4×4 cell in a run.
- -0.01 per completed decision step.
- -0.10 per observed health point lost between consecutive observations.
- -0.02 per observed hunger point lost.
- -2.00 on death.

**Reasoning**
- Spatial novelty creates a measurable objective without hand-authoring a Minecraft survival plan.
- Position is already part of the body's observation, so schema v2 exposes normalized horizontal X/Z position to the policy.
- PPO is a practical on-policy baseline for a small discrete action space and CPU-sized ActorCritic.
- Every transition is saved to SQLite so training behavior can be audited independently of the model checkpoint.

**Consequences**
- The original v1 untrained checkpoint is left untouched.
- Schema v2 has its own frozen baseline checkpoint at `checkpoints/minebrain_actor_critic_v2.pt`.
- PPO weights and optimizer state are saved separately to `checkpoints/minebrain_ppo_v2.pt`.
- SQLite schema v3 adds `transitions` and `training_updates`.
- A policy trained for spatial novelty is not presumed to have learned general Minecraft competence.
- Evaluate against the frozen baseline over repeated, comparable runs before claiming improvement.
