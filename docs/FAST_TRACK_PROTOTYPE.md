# Fast-Track First Prototype

The project is using an end-to-end prototype track so we can get a complete loop running before every research phase is fully expanded.

## What this prototype does

1. Mineflayer observes MINEBRAIN's current local state.
2. Node.js sends the observation over a TCP JSON Lines connection bound to 127.0.0.1.
3. Python encodes 12 bounded features and runs a small CPU ActorCritic model.
4. The untrained policy samples one of nine primitive actions.
5. Python stores the observation and selected action in SQLite, then returns the action.
6. Node.js validates the action against a fixed allowlist and applies it for at most 20 ticks.
7. Important events, including spawn, health changes, nearby-entity changes, death, and respawn, are recorded.
8. The initial model weights are saved separately from the SQLite experience database and reused on the next launch.

The body never receives an arbitrary Python method name or executable command. The only movement actions are idle, forward, backward, strafe left, strafe right, jump, forward+jump, look left, and look right. Attack, use, digging, crafting, and building are not exposed.

## Important: this policy is not trained yet

The ActorCritic network has a policy head and a value head. Both begin with random initial weights. The policy can turn observations into action probabilities and choose actions, but that is not evidence that it understands Minecraft.

The value output is only an untrained diagnostic. We will not call it a meaningful estimate until a training objective and update algorithm have been implemented and tested.

This prototype is for proving the whole perception -> neural policy -> action -> recorded experience loop. Learning is a separate milestone.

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

Expected startup information includes the ActorCritic checkpoint status (created_untrained on first run or loaded later), 12 observation inputs, 9 discrete actions, and listening only on 127.0.0.1:8765.

Leave this window open. The first launch creates checkpoints/minebrain_actor_critic.pt. That file stores model weights, not experiences.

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
- No reinforcement-learning updates yet.
- No claim of survival skill or improvement.
- The existing local test server uses offline mode and must remain bound to 127.0.0.1. Do not expose it to a LAN or the internet.
