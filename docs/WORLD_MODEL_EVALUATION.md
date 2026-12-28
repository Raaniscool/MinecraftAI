# Read-Only Evaluation of the Empirical Outcome Model

## Purpose

The outcome model is useful only if its forecasts can be evaluated against future
observations. This evaluator measures predictive quality independently of gameplay
skill. It does not test whether MINEBRAIN survives longer, completes tasks, or makes
better decisions.

## Method

The evaluator reads a single agent's transition history in ascending transition ID
order. It joins each transition to the observation before the action and the next
observation after the action. It supports both plain JSON payloads and the
zlib-json-v1 compressed payload columns.

The default split is chronological 70/30 by complete run when multiple runs are
available:
- Earlier runs initialize the model.
- Later runs form the held-out evaluation stream.
- Each held-out transition is predicted before that same transition is added to
  the model. This is prequential evaluation within the held-out run.
- If only one run exists, the evaluator falls back to a chronological within-run
  split and labels that limitation explicitly.

The contextual model uses action/context, action-wide, and global backoff. A
comparison model is configured to use only global statistics. Each model reports
the number of predictions it could make, so coverage is visible alongside error.

Metrics:
- Mean absolute error for reward.
- Mean absolute error for health delta.
- Mean absolute error for hunger delta.
- Mean absolute error for horizontal movement distance.
- Brier score for explicitly observed death probability.

The evaluator also reports usable, excluded, invalid/unpaired, training, and
evaluation transition counts.

## Exclusion rules

The evaluator requires matching attempt evidence for the same run, observation
sequence, and action. An immediate `neural_action_attempted` event is the preferred
evidence; compatible legacy positive attempt/outcome events are also accepted.

Any controller override or rejection excludes the transition from predictive
evaluation. For an override before dispatch, no attempt occurred. For a post-dispatch
override, the body does not currently attach a state snapshot from the moment of
interruption; the later observation may include another controller's actions, so
the result is censored rather than treated as a valid partial outcome. Failed task
outcomes with a confirmed attempt and a normal next observation are retained as
useful negative experience; actions never issued by the body are not.

A generic terminal flag is not treated as death. Death is recognized only when
the recorded reward components explicitly identify a death penalty. A terminal
death without a next observation can still contribute an explicit death target,
but no health/hunger/movement deltas are invented.

Only recorded override events can be interpreted. If control was delegated or
changed without a corresponding event record, the evaluator cannot know that from
the stored data. The online predictor and offline evaluator both exclude a
controller-interrupted transition until the body can provide a trustworthy
interruption-time state snapshot.

## Run

Use an isolated or copied database first. The CLI opens the database in SQLite
read-only mode and writes the report to a separate JSON file.

```powershell
python -m memory.world_model_eval --db data/minebrain_memory.sqlite3 --agent-id minebrain-001 --output reports/world_model_eval.json
```

Use the real agent ID from the database.

## How to interpret results

A lower error is useful only when comparing the same held-out transitions and
reporting the prediction coverage. A contextual model that predicts only a tiny
subset may have lower error simply because it abstains on difficult cases.

Predictive improvement is not causal evidence. The observed action was selected
by the historical policy in a particular context, and hidden variables may affect
the outcome. Better forecasts do not demonstrate that the policy has learned to
act better. To establish that, use a separate controlled baseline-vs-trained
gameplay evaluation with fixed seeds, comparable worlds, multiple trials, and
survival/task metrics.

## Safety and scope

- The database connection is read-only.
- No observation, transition, checkpoint, or PPO optimizer state is changed.
- The model is not automatically connected to action selection.
- The global baseline and contextual model are both observational predictors.
- Output includes limitations so the report is not mistaken for a survival score.
