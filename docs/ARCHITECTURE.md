# MinecraftAI Architecture

**Architecture status:** Proposed for Phase 1 implementation.  
**Scope:** One authenticated Minecraft Java player, one local server, one Python brain.

**Initial local runtime target:** Node.js 24.20.0 and Python 3.14.6 (reported installed on the user's PC); Java 21 JDK is not yet available on PATH. PyTorch's current Windows documentation lists Python 3.10–3.14 as supported. Verify the CPU-only PyTorch installation inside a project virtual environment before pinning dependencies.

## 1. System boundary

The system has four separate responsibilities:

1. **Minecraft server:** Owns world simulation, blocks, mobs, inventory rules, damage, death, and respawn.
2. **Body adapter:** Mineflayer connects as a normal protocol player, translates permitted observations into the bridge format, and applies permitted actions.
3. **Brain:** Python receives observations and chooses actions. PyTorch owns the policy and training loop.
4. **Persistence:** SQLite stores events and experiences; separate files store model and optimizer checkpoints.

The brain must not be allowed to mutate Minecraft state directly. It can only request actions from the adapter. The adapter validates each action before applying it.

## 2. Process layout

```text
+--------------------------+
| Minecraft Java server    |
| World simulation         |
+------------+-------------+
             |
             | authenticated Minecraft protocol
             v
+--------------------------+
| Node.js body adapter     |
| Mineflayer               |
| - observations           |
| - action execution       |
| - lifecycle events       |
+------------+-------------+
             |
             | TCP / JSON Lines
             | 127.0.0.1 only
             v
+--------------------------+
| Python brain             |
| - observation encoder    |
| - policy                 |
| - action selection       |
| - training               |
+------+-------------------+
       |
       +------------------------------+
       |                              |
       v                              v
+--------------------+       +---------------------+
| SQLite memory      |       | Model checkpoints   |
| events             |       | policy weights      |
| transitions        |       | optimizer state     |
| run metadata       |       | training metadata   |
+--------------------+       +---------------------+
```

The body adapter and brain can be restarted independently. Each process must handle the other process disappearing without crashing the Minecraft server or corrupting stored data.

## 3. Body adapter responsibilities

The Node.js adapter is intentionally not intelligent. It should:

- Connect to the configured local Minecraft server using normal authentication.
- Report connection, spawn, death, respawn, disconnect, health, hunger, inventory, and world events.
- Produce only the versioned observation fields allowed by the current experiment.
- Accept a small allowlist of movement, look, jump, attack/use, and hotbar actions.
- Enforce action duration limits and reject invalid inputs.
- Apply a safe neutral action when the brain disconnects or stops responding.
- Emit structured logs and useful errors.
- Never evaluate a survival strategy or select an objective.

Do not expose high-level helpers such as path-to-safety, find-shelter, gather-wood, or craft-tools to the policy in the initial experiment. Those would insert hand-authored competence into the body adapter.

## 4. Brain responsibilities

The Python process owns:

- Message validation and sequencing.
- Observation normalization and feature encoding.
- Neural policy inference.
- Action sampling.
- Training and evaluation.
- Event/transition persistence.
- Checkpoint load/save.
- Per-agent identity and experiment configuration.

The policy begins as a small, untrained model. A random policy is also retained as a control condition. The initial model architecture should be small enough for CPU use and easy to replace.

### Policy boundary

The policy receives a compact tensor representation, not a Minecraft wiki. Block, item, and entity categories should be represented as numeric IDs or embeddings with a game-version registry mapping. The model does not receive natural-language explanations of what those IDs mean.

The mapping used for evaluation and dashboards is stored separately from the input tensor, so we can inspect experiments without giving the policy extra semantic information.

## 5. Local bridge protocol

Use TCP bound only to `127.0.0.1`. Each message is one UTF-8 JSON object followed by a newline.

### Common envelope

Every message includes:
- `protocol_version`: integer protocol version.
- `message_type`: message kind.
- `agent_id`: stable agent identity.
- `sequence`: monotonically increasing message sequence.
- `run_id`: current experiment run.
- `sent_at_ms`: local timestamp for debugging.

### Observation message (illustrative)

```json
{
  "protocol_version": 1,
  "message_type": "observation",
  "agent_id": "agent-001",
  "run_id": "run-0001",
  "sequence": 42,
  "sent_at_ms": 0,
  "game": {
    "dimension_id": 0,
    "tick": 840,
    "time_bucket": 2
  },
  "player": {
    "position": [12.5, 65.0, -24.5],
    "rotation": [90.0, 0.0],
    "health": 20.0,
    "food": 20,
    "on_ground": true,
    "selected_hotbar_slot": 0
  },
  "inventory": [
    {"slot": 0, "item_registry_id": 0, "count": 1}
  ],
  "nearby_blocks": [
    {"relative_position": [0, -1, 1], "block_registry_id": 0}
  ],
  "nearby_entities": [
    {"entity_registry_id": 0, "relative_position": [3.0, 0.0, 1.0]}
  ]
}
```

This example illustrates the shape only. Registry IDs, observation radius, field-of-view rules, and exact fields must be finalized and tested in Phase 2. The brain must not receive hidden entities or a world-wide map.

### Action message (illustrative)

```json
{
  "protocol_version": 1,
  "message_type": "action",
  "agent_id": "agent-001",
  "run_id": "run-0001",
  "sequence": 43,
  "duration_ticks": 4,
  "controls": {
    "forward": true,
    "back": false,
    "left": false,
    "right": false,
    "jump": false,
    "sneak": false,
    "attack": false,
    "use": false
  },
  "look_delta": [0.0, 0.0],
  "hotbar_slot": 0
}
```

The actual action vocabulary is finalized after the Phase 1 smoke test. Duration and look changes must be clamped. No action message may contain executable code, shell commands, file paths, or arbitrary method names.

### Event messages

Lifecycle and important events should be separate messages or event records:
- connected
- spawned
- health_changed
- inventory_changed
- block_interaction
- entity_encounter
- damaged
- died
- respawned
- disconnected
- adapter_error

Events should include sequence/tick data so they can be aligned with the observation/action transition log.

## 6. Observation policy

The first version uses structured data, not screenshots.

### Candidate fields
- Player pose and rotation.
- Health and food.
- Inventory and selected hotbar slot.
- Local block grid within a fixed radius and field of view.
- Nearby entities subject to the declared visibility/range rule.
- A limited time/daylight signal if the experiment includes it.

### Excluded information
- Full map or unexplored terrain.
- Blocks and entities outside the permitted sensor boundary.
- Complete recipe tables.
- Wiki text or explicit block/item meanings.
- Server-only diagnostics that a player could not perceive.
- Precomputed tasks, plans, or "best action" recommendations.

An independent debug channel may collect server metrics for analysis, but it must never be forwarded to the policy unless the experiment explicitly defines that information as an observation.

## 7. Memory architecture

All persistent state is scoped by `agent_id` and `run_id`.

### SQLite database

Initial tables:
- `agents`: identity, creation time, configuration, schema version.
- `runs`: world/version/seed/settings, start/end, model checkpoint ID.
- `events`: timestamped events with structured payload.
- `transitions`: observation reference, action, reward (nullable before training), next observation reference, terminal flag.
- `discoveries`: observed locations/features and provenance.
- `checkpoints`: path, model version, training step, hash, timestamp.

Large observation arrays can be stored as compressed serialized blobs or bounded files referenced by the database. Database rows should remain queryable for run summaries.

### Checkpoint files

Model state must be stored separately from experience memory:
- policy weights
- optimizer/training state when needed
- training step and configuration
- observation/action schema versions
- model architecture version

Loading an old checkpoint with an incompatible schema must fail clearly rather than silently remapping weights.

### Automatic persistence behavior

- Write important lifecycle events as they occur.
- Batch high-frequency observations/transitions into small transactions.
- Flush periodically and on clean shutdown.
- Store a run manifest.
- On startup, detect unfinished runs and offer a recover/resume path.
- Never let a disk-write failure silently discard all subsequent memory.

## 8. Action safety and reliability

- Allowlist actions; never dispatch arbitrary calls based on a string supplied by Python.
- Limit action duration and look delta.
- Add a watchdog for brain process timeouts.
- Default to neutral controls if a response is late or malformed.
- Validate every field and numeric range.
- Keep all bridge traffic local.
- Log rejected messages without crashing the game adapter.
- Do not write auth tokens, passwords, or private world data to source control.

## 9. Monitoring and experiment record

The console should report:
- connection and spawn state
- current agent/run ID
- health and food
- current action
- action/observation rate
- time alive and deaths
- distance travelled
- memory write count
- checkpoint status
- server tick rate and process resource use

Each experiment folder should include:
- run manifest
- software versions
- world seed and server configuration
- observation/action schema version
- policy/checkpoint identifier
- reward definition, if training is enabled
- metrics summary
- known limitations

## 10. Future extension points

- Fabric server-side sensor addon, only if Mineflayer lacks required telemetry.
- Server-side FakePlayer agents for controlled multi-agent experiments, after validating their behavioral differences.
- Visual input and learned visual perception.
- Recurrent or hierarchical policies.
- Multiple agents and controlled knowledge transfer.

These are extension points, not Phase 1 dependencies.
