# MINEBRAIN problem-solving analysis

**Status:** Implemented read-only analysis of diagnostic ZIPs. In-world obstacle creation and escape labels are still supplied by the experimenter; the analyzer does not control Minecraft or MINEBRAIN.

## What the analyzer does

The analyzer reads an existing `minebrain-diagnostics-*.zip` and produces:

- `problem-solving-report.md`: a readable run-by-run summary.
- `problem-solving-report.json`: machine-readable metrics and provenance.
- `decision-timeline.csv`: one row per policy decision, including selected action, action parameters, value estimate, selected-action probability when available, and the corresponding observed position.
- `annotations.template.json`: a starter file for evaluator-only trial labels.

It reports action frequencies, adjacent repeated action names, strategy switches, same-action repeats while the player position barely changed, position coverage and displacement, body action-attempt/outcome events, transitions/rewards, PPO update metrics, and environmental-perception field coverage.

The tool uses Python's standard library only. It does not connect to Minecraft, open the SQLite database, update memory, change checkpoints, or feed evaluator labels back into the policy.

## 1. Record an experiment

Run one obstacle trial in Minecraft and let the normal body/brain recorder save the session. Use a separate run per trial. Record which layout and initial conditions you used.

For a single run, export diagnostics:

```powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3"
```

For a set of saved runs:

```powershell
.\tools\export-diagnostics.ps1 -DatabasePath "data\movement-trials\perception-test.sqlite3" -AllRuns
```

The ZIP is an immutable evidence snapshot. The analyzer reads it without extracting or modifying the archive.

## 2. Analyze the ZIP

```powershell
.\tools\analyze-problem-solving.ps1 -DiagnosticsZip "diagnostics\minebrain-diagnostics-run-....zip"
```

The output is written to a folder named after the ZIP under `diagnostics\problem-solving\`.

Open `problem-solving-report.md` for a quick read, or inspect `decision-timeline.csv` to follow the selected action sequence. Upload the original diagnostic ZIP when asking for an independent review; the report alone omits the full observation/event payloads.

## 3. Add evaluator-only escape labels

The generated `annotations.template.json` contains one entry per run. Copy it to `annotations.json` and fill the fields after the Minecraft trial. Example:

```json
{
  "schema_version": 1,
  "trials": [
    {
      "run_id": "run-2026-12-31T17-00-00Z",
      "trial_id": "ps01-trial-01",
      "scenario_id": "PS-01",
      "layout_id": "hole-a",
      "escaped": true,
      "escape_observation_sequence": 42,
      "independent_baseline": false,
      "checkpoint_sha256": null,
      "memory_snapshot_sha256": null,
      "world_seed": 12345,
      "notes": "Exited the hole; no manual input was given."
    }
  ]
}
```

Then rerun:

```powershell
.\tools\analyze-problem-solving.ps1 `
    -DiagnosticsZip "diagnostics\minebrain-diagnostics-run-....zip" `
    -AnnotationsPath "diagnostics\problem-solving\minebrain-diagnostics-run-....\annotations.json"
```

### Annotation field definitions

- `run_id`: exact run ID from the diagnostic ZIP.
- `trial_id`: human-readable unique trial identifier.
- `scenario_id`: benchmark condition, such as `PS-01` or `PS-05`.
- `layout_id`: exact obstacle layout variant. Use the same value only for identical layouts.
- `escaped`: evaluator's after-the-fact yes/no judgment.
- `escape_observation_sequence`: the first observation sequence where the evaluator confirms the player is outside the obstacle. It must exist in `observations.jsonl`. Leave it null when the trial did not escape.
- `independent_baseline`: true only when the trial started from an independently restored baseline, not from a prior trial's updated memory.
- `checkpoint_sha256`: SHA-256 of the checkpoint actually loaded for this trial, when independently verified. Do not copy a hash merely because a checkpoint file appears in the ZIP inventory; file presence does not prove it was loaded.
- `memory_snapshot_sha256`: SHA-256 of the exact pre-trial database/memory snapshot used for the trial.
- `world_seed`: the Minecraft world seed used for the trial.
- `notes`: brief factual context. Do not put subjective interpretations such as "understood the problem" here.

When at least two trials in one scenario are labelled independent, the analyzer reports a strict baseline as confirmed only if the checkpoint hashes, memory snapshot hashes, layout IDs, world seeds, and first agent-visible observation fingerprints all match. This is a consistency check, not proof that every hidden server-side condition matched.

## Metrics and interpretation

- **Repeated adjacent action rate:** fraction of adjacent policy-decision pairs that chose the same action name.
- **Strategy switches:** number of adjacent decisions where the selected action name changed.
- **Stationary same-action repeats:** same action selected consecutively while observed 3D position changed by at most 0.20 blocks. The world may still have changed, so this is not automatically a no-progress measurement.
- **Action-parameter repeats:** adjacent decisions with the same action name and exactly equal raw parameter fields. Indices such as `target_index` are local to one observation and do not prove the same world object was selected.
- **Horizontal path length:** sum of horizontal distances between adjacent observation records that both contain position. Event records can occupy global sequence numbers between observations.
- **Net horizontal displacement:** horizontal distance between the first and last available positions.
- **Policy attempts/outcomes:** body events are counted separately from selected policy decisions. A selected action is not assumed to have executed.
- **Escape success rate:** calculated only from separate evaluator annotations. It is never inferred from policy actions, rewards, or movement alone.

The analyzer intentionally does not claim that an agent understands an obstacle, has a causal model, or has learned a reusable strategy. Repeated success with a frozen policy establishes repeatability; improvement across controlled checkpoints and held-out layouts is needed for stronger claims.

## Benchmark discipline

For a strictly independent repeatability baseline, each trial must start from the same policy checkpoint and same pre-trial memory snapshot. Do not run all trials against one evolving memory database and label them independent. Keep a separate learning-over-repetition series for tests where memory and checkpoints are allowed to evolve.

Keep the evaluator separate from the agent. The annotation file is read only by this analysis command after the trial; it is not sent to the body, policy, rewards, or training loop.
