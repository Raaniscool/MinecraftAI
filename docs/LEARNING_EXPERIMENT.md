# MINEBRAIN v0.2: Experience-Based Learning

## Objective

Train the existing ActorCritic policy with PPO to improve one explicit behavior: exploring previously unvisited areas of the local survival world. This is a controlled experiment, not a claim that the agent has learned general Minecraft competence.

## Reward definition

Each completed action transition receives:

- +1.00 the first time the agent enters a new 4×4 horizontal X/Z cell during that run.
- -0.01 per decision step, so remaining still forever is not neutral.
- -0.10 per point of health lost and -0.02 per point of hunger lost.
- Up to -0.10 per decision while health remains below 10.
- Up to -0.06 per decision while hunger remains below 6.
- -8.00 when a death event closes the current episode.

The starting cell receives no discovery reward. A cell can only award discovery once per run. Low-state penalties continue while health or hunger remains in a dangerous range, so feedback is not limited to the transition where the value first dropped. These are learning signals, not hard-coded action priorities; the neural policy still selects actions. The primary experiment remains spatial exploration, not general Minecraft competence.

## Learning algorithm

- Policy/value network: shared 2-layer MLP ActorCritic, 12 observation features, 9 discrete actions.
- Algorithm: Proximal Policy Optimization (PPO) with clipped policy objective and generalized advantage estimation (GAE).
- Discount factor: 0.99.
- GAE lambda: 0.95.
- Policy clip ratio: 0.20.
- Rollout size: 32 completed transitions; a clean run end trains a smaller batch when at least 8 transitions are available.
- Update epochs: 4.
- Learning rate: 0.0003.
- Entropy coefficient: 0.01.
- Value loss coefficient: 0.5.
- Gradient norm limit: 0.5.

These are initial experimental settings, not optimized hyperparameters. Training updates are logged with reward mean/sum, policy loss, value loss, entropy, approximate KL, clip fraction, batch size, and cumulative timesteps.

## Transition alignment

A transition is finalized only when the next observation arrives. It stores the prior observation, chosen action, old action log-probability, critic output, reward, next observation, and terminal flag. A death event closes an episode with a terminal penalty. A clean run-end closes the final pending transition and flushes a smaller rollout if it meets the minimum batch size.

Transitions are written to SQLite before being added to the PPO rollout. Thus the recorded experience remains available even if a partial in-memory rollout is too small to train.

## Checkpoint separation

- `checkpoints/minebrain_actor_critic_v2.pt`: schema-v2 untrained baseline, created once and never overwritten by PPO.
- `checkpoints/minebrain_ppo_v2.pt`: trained policy plus optimizer state, atomically replaced after each PPO update.
- `data/minebrain_memory.sqlite3`: observations, events, decisions, transitions, and training metrics.

The older v1 checkpoint is not modified. The v2 encoder adds normalized horizontal world position while keeping the input width at 12; its schema version is therefore distinct.

## Run on Windows

Stop old body and brain processes first. Keep the Minecraft 1.21.11 server running on the existing localhost-only configuration.

Pull the changes:

    cd "$HOME\Documents\MinecraftAI"
    git pull

Run all automated tests:

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v
    node --check .\src\memory_bridge.js
    node --check .\src\body_agent.js

Start the Python brain in PowerShell window 1:

    .\.venv\Scripts\python.exe -m brain.server

Start the Mineflayer body in PowerShell window 2:

    node .\src\body_agent.js

Let MINEBRAIN explore for a few minutes so it can collect at least 32 completed transitions. The brain terminal should eventually report a PPO update. For a shorter run, stop the body with Ctrl+C first; if at least 8 transitions are available, the brain will train on the smaller final rollout.

Inspect memory and training metrics:

    .\.venv\Scripts\python.exe -m memory.inspect

Stop the body before stopping the Python brain. On the next launch, the brain should report `loaded_trained` if a PPO checkpoint was saved.

To evaluate the preserved untrained baseline without training, use:

    .\.venv\Scripts\python.exe -m brain.server --baseline

To evaluate the saved PPO-trained policy without changing its weights, use:

    .\.venv\Scripts\python.exe -m brain.server --eval-trained

The frozen trained-evaluation mode requires an existing
`checkpoints/minebrain_ppo_v2.pt` file. It exits with a clear error if that
checkpoint is missing. The `--baseline` and `--eval-trained` modes are
mutually exclusive, and both disable PPO updates.

After a run ends, inspect recent per-run metrics with:

    .\.venv\Scripts\python.exe -m memory.evaluate --limit 5

To inspect a specific run, pass its ID:

    .\.venv\Scripts\python.exe -m memory.evaluate --run-id <run-id>

The report includes unique 4x4 X/Z cells, horizontal path distance, net
displacement, health and hunger decreases, deaths, reward, and action counts.
Use the run ID and startup policy-mode log to identify which policy was tested.

Do not run two brain servers simultaneously because both use port 8765.

## Action outcome telemetry and state-based reward (feature branch)

The body still records whether a neural-policy action was accepted, rejected, or completed. These events are telemetry for debugging and evaluation only. The reward function does not award points or apply penalties based on an action's name or whether its adapter returned success. This prevents the model from being taught that gathering, crafting, eating, attacking, or interacting is inherently good or bad.

The current reward is based on measured state and terminal outcomes:
- +1.00 once per newly visited 4x4 horizontal cell in a run.
- -0.01 per decision step.
- -0.10 per point of health lost.
- -0.02 per point of hunger lost.
- A bounded per-step cost for remaining at low health or hunger.
- -8.00 on death.

The death and low-state signals give negative value to those outcomes, but they do not issue commands or select a strategy. MINEBRAIN must learn which actions improve its future state. Action-level bonuses were removed because a successful API call is not necessarily a useful consequence. The six retired hostile-summary encoder positions are zero-filled for v8 checkpoint compatibility. The current v10 model uses observation schema v9 (805 features) and adds 64 placement-candidate features plus one zero-initialized `place_block` action row. Legacy v8/v9 model checkpoints are migrated by preserving their previous input/action weights and zero-initializing only the new placement inputs/action row; optimizer state is reset for the changed action/observation shape.

The run evaluator reports neural action attempts/successes/failures and counts measured outcomes such as verified block breaks, item pickups, completed eating, and evidence-ready curiosity questions. These counts are evaluation telemetry, not direct intrinsic rewards. Use them alongside cells visited, distance, health/hunger loss, and deaths.

The current reward remains an experiment, not a complete model of value. The spatial novelty bonus still defines exploration as desirable, and the low-health/low-hunger penalties are hand-designed signals. A later learning study should compare alternative reward designs and test whether improvements generalize beyond the specific reward objective.

Evaluation still requires repeated comparable runs:
1. Freeze a baseline checkpoint and a trained-policy checkpoint.
2. Run each policy for comparable durations and world conditions.
3. Compare successful action rates and underlying world outcomes, not reward alone.
4. Keep evaluation runs separate from training runs and record checkpoint/run IDs.


## Evaluation discipline

One run with a rising reward does not prove learning. Compare the trained checkpoint against the frozen baseline across multiple runs of similar duration and comparable world conditions. Record mean discovery reward, unique cells visited, distance traveled, health loss, deaths, and action distribution. The reward itself can be gamed, so inspect the underlying exploration metrics rather than relying only on PPO loss or reward.

## Current limitations

- The first reward is sparse and spatial; it does not describe a full task or general survival.
- Observations are low-dimensional structured features, not screenshots or full block grids.
- The policy is feed-forward and has no recurrent memory inside the network.
- The rollout buffer is in memory; completed transitions are persistent in SQLite, but partial rollouts smaller than the training threshold are not replayed automatically after a brain-process restart.
- The trained model should be treated as experimental until it beats the baseline in repeated evaluations.
- Keep the Minecraft server and bridge bound to 127.0.0.1. Do not expose the offline-mode test server or brain bridge to other devices or the internet.