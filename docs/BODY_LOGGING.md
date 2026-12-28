# Body-agent console logging

The body agent now uses compact, filtered, one-line console messages by default. High-volume telemetry such as inventory snapshots, entity range changes, movement state updates, and individual neural action attempts stays in the memory/dashboard event stream instead of flooding the PowerShell window.

Important gameplay and diagnostic events remain visible, including combat, eating, health and hunger changes, deaths, respawns, disconnects, and errors.

## Enable detailed logs in PowerShell

Set the environment variable in the same PowerShell window before starting the body agent:

```powershell
$env:MINEBRAIN_BODY_LOG_LEVEL = "verbose"
node .\src\body_agent.js
```

Return to compact mode by closing that PowerShell window, or run:

```powershell
Remove-Item Env:MINEBRAIN_BODY_LOG_LEVEL -ErrorAction SilentlyContinue
```

This changes console output only. Events continue to be sent to the memory bridge and dashboard telemetry.
