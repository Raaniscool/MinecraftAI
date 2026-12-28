# Body-agent PowerShell output

The body-agent PowerShell window is compact by default. It prints one short line for important events, such as login/spawn, selected policy actions, attacks, eating, health or hunger changes, active status effects, crafting/building results, death, respawn, disconnects, and errors.

Example normal output:

```text
[11:24:07] BODY LOGIN
[11:24:08] BODY SPAWN
[11:24:09] BODY ACT move_forward 12t
[11:24:10] BODY ATTACK zombie 2.3m
[11:24:11] BODY HP 20→16
[11:24:12] BODY EFFECT +hunger L1
[11:24:15] WARN DEATH
[11:24:18] BODY RESPAWN
```

High-volume telemetry, including full inventory snapshots, entity range changes, and raw observation JSON, is hidden from the normal console. The events still go to the local memory bridge and dashboard telemetry. Normal output is not the complete experience log.

## Enable detailed logs

Set the environment variable in the same PowerShell window before starting the body agent:

```powershell
$env:MINEBRAIN_BODY_LOG_LEVEL = "verbose"
node .\src\body_agent.js
```

Verbose mode includes normally filtered events, event details, and full observation snapshots. Return to compact mode by closing that PowerShell window or running:

```powershell
Remove-Item Env:MINEBRAIN_BODY_LOG_LEVEL -ErrorAction SilentlyContinue
```
