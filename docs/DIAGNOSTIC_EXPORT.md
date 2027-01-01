# MINEBRAIN diagnostic export

The diagnostic exporter packages the existing SQLite evidence into one ZIP. It is read-only and does not add a second recorder or alter MINEBRAIN's decisions.

## Export the latest run

From the repository root in PowerShell:

~~~powershell
.\tools\export-diagnostics.ps1
~~~

For the isolated environmental-perception test database:

~~~powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3"
~~~

The command selects the latest saved run for minebrain-001 and writes a timestamped ZIP in diagnostics. Upload that ZIP directly when requesting a session review.

## Other selections

Export one exact run:

~~~powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3" -RunId "run-..."
~~~

Export every saved run for the agent:

~~~powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3" -AllRuns
~~~

Include checkpoint files as well as their SHA-256 metadata:

~~~powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3" -IncludeCheckpoints
~~~

Checkpoint inclusion is optional and capped at 128 MiB total. Hashes and file metadata are included either way.

## What's inside the ZIP

- summary.md: readable overview, event/action counts, transition metrics, and perception-field coverage.
- manifest.json: selected run IDs, database schema, source Git revision, observation/model versions, runtime details, counts, and checkpoint hashes.
- observations.jsonl: complete stored observation payloads, not shortened summaries.
- events.jsonl: complete event payloads, including action-attempt and execution-outcome events.
- decisions.jsonl: selected policy actions, parameters, action probabilities, and stored policy context.
- transitions.jsonl: action/reward/next-observation links and reward components.
- training_updates.jsonl: PPO training metrics.
- agents.jsonl: exported agent identity metadata.
- runs.jsonl: run start/end metadata.
- tables/: every remaining agent/run-scoped memory table, including entity associations and important episodes where present.
- schema.sql: table and index definitions.

JSONL means one complete JSON object per line. It supports large sessions without loading all observations into memory.

## Consistency and safety

The exporter opens SQLite in read-only mode and pins a read snapshot at the beginning. It can run while the brain is connected; it exports records committed and visible at the start of the read snapshot. It does not pause the body, change the database schema, migrate the database, overwrite checkpoints, or influence behavior.

Checkpoint weights are not included unless IncludeCheckpoints is explicitly supplied. The default archive records checkpoint filenames, sizes, modification times, and SHA-256 hashes.

The observation terminal dump is separately opt-in. Do not set MINEBRAIN_BODY_LOG_OBSERVATIONS=1 during normal runs. MINEBRAIN_BODY_LOG_LEVEL=verbose enables detailed event formatting but does not enable full observation dumps by itself.
