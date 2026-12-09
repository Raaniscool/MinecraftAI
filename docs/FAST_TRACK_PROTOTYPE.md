# Fast-Track First Prototype

The project is using an end-to-end prototype track so we can get a complete loop running before every research phase is fully expanded.

## What this prototype does

1. Mineflayer observes MINEBRAIN's current local state.
2. Node.js sends the observation over a TCP JSON Lines connection bound to 127.0.0.1.
3. Python encodes 12 bounded features and runs a small CPU ActorCritic model.
4. The untrained or PPO-trained policy samples one of nine primitive actions.
5. Python stores the observation and selected action in SQLite, then returns the action. After the next observation arrives, it finalizes the previous observation/action/reward/next-observation transition.
6. Node.js validates the action against a fixed allowlist and applies it for at most 20 ticks.
7. Important events, including spawn, health changes, nearby-entity changes, death, and respawn, are recorded.
8. The untrained baseline and PPO-trained model/optimizer checkpoints are stored separately from the SQLite experience database.
9. PPO trains from completed spatial-exploration transitions and records update metrics.

The body never receives an arbitrary Python method name or executable command. The only movement actions are idle, forward, backward, strafe left, strafe right, jump, forward+jump, look left, and look right. Attack, use, digging, crafting, and building are not exposed.

## Important: this policy is not trained yet

The ActorCritic network has a policy head and a value head. The first baseline starts untrained. The learning-enabled server can now apply PPO updates from a defined reward, but one update is not proof that MINEBRAIN understands Minecraft or has improved at exploration.

The first reward gives +1 for a newly visited 4x4 horizontal grid cell, -0.01 per action step, -0.10 per point of health lost, -0.02 per point of hunger lost, and -2.00 on death. The starting cell receives no discovery reward and each later cell only counts once per run. See [Learning experiment](LEARNING_EXPERIMENT.md) for the PPO settings and evaluation rules.

The original v1 checkpoint is untouched. A new schema-v2 untrained baseline is saved separately from the PPO-trained checkpoint. Training data and metrics remain in SQLite.

## Run it on Windows

Before starting, stop any older body_memory.js or memory.server process using port 8765. Keep the Minecraft 1.21.11 server running on localhost.

### 1. Pull the new code

Open PowerShell in the repository and run:

    cd "$HOME\Documents\MinecraftAI"
    git pull

### 2. Run automated checks

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v
    node --check .\src\memory_bridge.js
    node --check .\src\body_agent.js

All Python tests should pass. The two Node commands should return without syntax errors.

### 3. Start the Python brain

In PowerShell window 1, run:

    cd "$HOME\Documents\MinecraftAI"
    .\.venv\Scripts\python.exe -m brain.server

Expected startup information includes the checkpoint status, policy mode (PPO learning enabled by default), 12 observation inputs, 9 discrete actions, PPO rollout size of 32, and listening only on 127.0.0.1:8765.

Leave this window open. The first launch creates checkpoints/minebrain_actor_critic_v2.pt as the preserved untrained baseline. PPO updates are saved separately to checkpoints/minebrain_ppo_v2.pt. Both are separate from the SQLite experience database.

### 4. Start the Mineflayer body

In PowerShell window 2, run:

    cd "$HOME\Documents\MinecraftAI"
    node .\src\body_agent.js

MINEBRAIN should join the local Minecraft world. It sends an observation about once per second and applies the action returned by Python. Watch the terminal for [MINEBRAIN ACTION] messages and watch the avatar in-game.

The body adapter clamps action duration and only executes its fixed movement allowlist. If the Python brain is unavailable, the body refuses to start.

### 5. Inspect saved memory

In PowerShell window 3, run:

    cd "$HOME\Documents\MinecraftAI"
    .\.venv\Scripts\python.exe -m memory.inspect

The report includes observation and event records, neural decision counts by action, recent decisions linked to observation sequence numbers, and agent/run IDs.

### 6. Stop cleanly and restart

Press Ctrl+C in the body window first. Then stop the Python brain with Ctrl+C. Inspect memory again. The cleanly ended run should be marked completed.

Restart the brain and body. The new session should have a new run ID, while older observations and decisions remain in the same SQLite database. The model checkpoint should report loaded, showing that the initial weights were restored separately from experience memory.

## Current limits

- One agent only.
- One-second observation cadence.
- Nine primitive actions; no combat or inventory interactions.
- PPO now trains toward spatial novelty, but general survival or Minecraft competence is not claimed.
- Compare trained and untrained policies over repeated runs before claiming improvement.
- Partial PPO rollouts smaller than eight transitions remain stored as transitions in SQLite but are not automatically replayed after restarting the brain process.
- The existing local test server uses offline mode and must remain bound to 127.0.0.1. Do not expose it to a LAN or the internet.
