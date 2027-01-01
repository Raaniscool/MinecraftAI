# MINEBRAIN Continuation Handoff
**Prepared:** 2026-12-31  
**Purpose:** Give a new ChatGPT conversation enough context to continue MINEBRAIN without restarting the project or treating uncertain observations as proven capabilities.

## 1. Project goal

MINEBRAIN is an experimental Minecraft Java Edition agent. The long-term goal is an agent that develops useful behavior through observation, action, experience, memory, and learning rather than relying on a large collection of hand-written survival rules.

Important design interests:
- Curiosity and exploration that emerge from the agent's learning process.
- Meaningful responses to danger, damage, hunger, and other consequences.
- Short-term/working memory and selective compressed long-term memory.
- Learning from successful and unsuccessful experiences.
- Survival, navigation, resource gathering, crafting, building, and eventually more complex goals.
- Eventually connecting MINEBRAIN with ImageAI and a language AI, while keeping the systems modular.
- CPU-friendly operation on ordinary local hardware.

Do not claim the agent has human-like feelings, consciousness, general intelligence, or genuine motivations. Treat emotion-like dashboard signals as telemetry-derived estimates only.

## 2. Main repository and known environment

- Main repository: https://github.com/Raaniscool/MinecraftAI
- Main local checkout previously used: `C:\Users\Raani\Documents\MinecraftAI`
- Isolated test checkout previously used: `C:\Users\Raani\Documents\MinecraftAI-Test`
- Main Minecraft server folder previously used: `C:\Users\Raani\Documents\MinecraftAI-Server-1.21.11`
- Minecraft Java server: 1.21.11, loopback port 25565, `online-mode=false`, max players 3.
- Isolated DeathTest server: port 25566.
- Python brain: port 8765.
- Dashboard telemetry: port 8766.
- Windows development environment, Java 21, Node.js 24, Python with CPU PyTorch; no CUDA GPU was available.
- Hardware previously reported: about 11.7 GB RAM and Intel integrated graphics.
- The README in the repository is the authoritative starting point for architecture and setup, but it may lag behind later local changes. Inspect the actual branch, commit, files, and tests before making claims.

## 3. Architecture and existing work described by the repository

The repository README describes:
- Mineflayer as the player-body adapter.
- A Node.js body adapter communicating with a Python/PyTorch brain through localhost TCP / JSON Lines.
- Structured, bounded observations and allowlisted actions.
- SQLite for recorded experience and events.
- Separate model checkpoints.
- An ActorCritic/PPO learning path and spatial novelty reward experiment.
- Autonomous block actions as an opt-in bounded feature.

The README's principles are important:
1. Build and verify the body/bridge before claiming brain capability.
2. Keep game integration separate from learning.
3. Do not give the brain hidden world knowledge outside its sensor model.
4. Distinguish stored memory from learned skill.
5. Measure untrained baseline behavior before claiming improvement.
6. Keep the initial agent lightweight.
7. Preserve separate agent identities, experience, and checkpoints.
8. Make experiments reproducible.

The README says the first PPO experiment rewards discovery of new 4x4 horizontal world cells, with small step and damage costs. That is a narrow exploration objective, not proof of broad Minecraft competence.

## 4. Recent observed behavior: movement and the island test

The last unfinished discussion was about a zombie and MINEBRAIN's movement.

User observations:
- A zombie was spawned near MINEBRAIN.
- MINEBRAIN appeared to sprint-jump away.
- On closer inspection, the user thought it might simply be traversing in one direction.
- It continued across a sea and reached an island.

Current interpretation is **unknown**. Do not label this as successful zombie evasion or intelligent exploration without controlled evidence.

### Immediate next experiment

Determine whether the movement is:
A. ordinary traversal/navigation,
B. exploration driven by novelty,
C. threat-conditioned fleeing,
or some combination.

Run controlled, repeatable trials with logs and comparable starting conditions:

1. **No-threat control:** observe movement with no nearby hostile entities.
2. **Threat condition:** repeat from a comparable setup with a zombie nearby.
3. **Threat removed:** observe whether the movement pattern changes after the zombie is no longer nearby.
4. **Threat distance variation:** compare behavior at safe, non-contact distances, without forcing damage.
5. **Destination behavior:** once it reaches the island, record whether it explores locally, pauses, turns back, or continues in the same direction.
6. Repeat trials enough times to avoid drawing conclusions from one run.

Record at minimum:
- Timestamp and trial ID.
- Position and displacement over time.
- Horizontal speed and whether sprinting/jumping are actually active.
- Heading / direction changes.
- Nearby hostile entity count and distance, if those are available to the brain through its permitted observations.
- Health and hunger.
- Chosen action and policy output, if logged.
- Whether any safety override or hard-coded controller intervened.
- Start conditions and world terrain.

Compare movement before, during, and after the threat condition. If the brain does not receive a relevant threat observation, it cannot be credited with learning a threat response from that information. Inspect the real observation/action path rather than inferring from the visible game alone.

Do not modify behavior first. Instrument and measure the current behavior, then make the smallest justified change.

## 5. Important known behavior and unresolved issues

Past observations and tests mentioned:
- MINEBRAIN has connected, spawned, died, and respawned.
- It has detected nearby entities in earlier smoke tests.
- It has eaten rotten flesh.
- It has been seen sneaking/standing and moving through terrain.
- User observed frequent dirt placement.
- In earlier hostile-entity tests involving zombies, drowned, and a witch, it sometimes used a diamond sword and then ran.
- Lava escape was previously weak.
- Inventory expansion, eating, crafting, furnaces, chests/barrels, house-building, and longer survival are desired areas, but do not assume these are all implemented or working.
- Earlier memory inspection showed agent `minebrain-001`, 40 runs, roughly 33k events, 14k observations, and 14k decisions. These are historical figures and must be refreshed before being quoted as current.
- Earlier brain logs mentioned input/action counts and checkpoint `minebrain_ppo_v5.pt`; verify actual current files and logs before assuming this is still the active checkpoint.
- Inventory target discussed: slots 0–45 including armor/offhand, but inspect current implementation before changing it.

## 6. Dashboard work

Separate repository: https://github.com/Raaniscool/MINEBRAIN-Dashboard-Releases

An experimental Tauri compact-dashboard branch was used:
- Branch: `work/tauri-compact-dashboard-20261229`
- Draft PR #9: https://github.com/Raaniscool/MINEBRAIN-Dashboard-Releases/pull/9
- Actions run previously discussed: https://github.com/Raaniscool/MINEBRAIN-Dashboard-Releases/actions/runs/52666013461

The Mind page was intended to show five telemetry-derived signals:
- Curiosity
- Caution
- Satisfaction
- Frustration
- Excitement

It also shows vitals and recent history. Signals should be described as heuristic estimates inferred from telemetry, not subjective feelings. If telemetry is absent, show waiting/unknown rather than fabricating values.

Past work mentioned:
- `mind-state.js` for signal estimation.
- Mind page navigation and rendering in the frontend.
- Tests for the signal estimator and UI integrity.
- Tauri frontend preparation.
- Fixes for missing icon generation, frontend preparation before Rust checks, and a Rust borrow issue.

**Verification warning:** A previous conversation claimed a successful Tauri build and a 2.05 MB installer, but the final artifact details were not independently confirmed in the available record. Before providing a download or claiming success, inspect the actual GitHub Actions run, jobs, logs, and artifacts. Do not merge the experimental Tauri branch or publish a release without the user's permission. Keep the existing Electron dashboard untouched.

## 7. Recommended order of work

### Stage 1: Establish the actual current state
- Inspect repository default branch, recent commits, working tree if available, and project structure.
- Check current runtime versions and configuration only where relevant; do not waste time repeating already verified setup checks without a reason.
- Inspect current observation schema, action schema, policy, movement controller, safety overrides, and telemetry logging.
- Inspect the latest brain logs, checkpoint metadata, and memory database summary.
- Run existing tests before editing and preserve their baseline results.

### Stage 2: Resolve the movement question
- Add or verify instrumentation for movement, threat distance, policy actions, and overrides.
- Run the controlled island/threat experiments from Section 4.
- Produce a short evidence table with trial conditions and results.
- Decide whether behavior is navigation, novelty exploration, threat response, or not yet distinguishable.
- Do not use a single anecdotal run as proof.

### Stage 3: Audit learning versus scripted behavior
For every behavior being credited to the AI, trace:
- What observation the brain received.
- What action the policy selected.
- Whether a controller transformed or overrode it.
- What reward/feedback was recorded.
- Whether parameters changed through training.
- Whether the behavior repeats in a held-out test.

Clearly label hard-coded behavior, policy-selected behavior, learned behavior, and unverified behavior separately.

### Stage 4: Improve the most important survival gaps
Prioritize only after evidence identifies the bottleneck. Candidate areas:
- Threat awareness and safe disengagement.
- Hunger/eating decisions.
- Lava and fall hazard response.
- Inventory use and item retention.
- Resource collection and tool selection.
- Crafting and storage interactions.
- Memory consolidation and learning from consequences.

Avoid adding many features at once. Each change needs a focused test and regression check.

### Stage 5: Longer evaluation
- Run repeated seeds/trials with fixed configurations.
- Compare untrained baseline, current checkpoint, and new checkpoint.
- Report survival duration, distance explored, damage, deaths, resource outcomes, and task success as appropriate.
- Keep training and evaluation worlds/seeds separated where practical.
- Save experiment configuration, code commit, checkpoint, and metrics.

## 8. Working rules for the assistant

The new chat must:
- Treat prior assistant claims as hypotheses until independently verified.
- Assume its own analysis and code may contain mistakes. Re-check the actual diff, run tests, inspect logs, and verify outcomes before reporting.
- Never invent file paths, commit hashes, test results, model sizes, benchmark numbers, or artifact links.
- Read relevant source files before editing. Do not make broad speculative rewrites.
- Prefer small, isolated, reversible changes.
- Preserve user work and existing behavior unless a change is explicitly needed.
- Explain exactly what changed, why, and what was tested.
- Distinguish tests that passed from tests not run, and local results from CI results.
- Do not claim a feature is learned merely because the agent performed it once.
- Keep the user informed with concrete progress and next steps, not generic status messages.
- Ask only when an essential choice is missing; otherwise proceed with sensible, clearly stated assumptions.

## 9. First task for the new chat

Start by reviewing this handoff and the current GitHub repository state. Then inspect the movement-related source and telemetry/logging path, identify what data is already available, and propose the smallest instrumentation or experiment needed to distinguish navigation/exploration from threat response.

Do not immediately rewrite the movement system. First establish what the current implementation actually does and what evidence it records.
