# Predictive Outcome Model and Intrinsic Motivation Signals

This phase adds two small, independently testable cognitive components. On this
research branch they are connected to the brain-server lifecycle as diagnostic
side-channel systems, but they do not select actions, alter PPO reward, or add
inputs to the current checkpoint.

## One-step outcome model

The module brain/world_model.py maintains online Welford statistics for:
- reward,
- health delta,
- hunger delta,
- horizontal movement distance,
- explicitly observed death frequency.

Statistics are recorded at three levels:
1. action plus coarse pre-action context,
2. action across all contexts,
3. global across all actions.

Prediction uses the most specific bucket with sufficient support, then backs off to
action-level and global estimates. Every prediction reports sample support,
uncertainty, the source level, and causal_claim_allowed=false.

The context is built only from the previous observation: dimension and biome,
coarse health/hunger bands, and up to eight visible entity names or legacy numeric
registry IDs. Stable names are preferred when available, with numeric-ID fallback
for old snapshots. Dimension and biome are read from the body's nested environment
object, with flat-field compatibility. The model never uses the post-transition
state to construct the context used for that same sample.

The model rejects transitions unless the caller confirms that the policy action
was attempted. The body emits an immediate `neural_action_attempted` event when
dispatching a policy action; the later outcome event separately records task
success or failure. Failed-but-attempted actions remain useful negative experience
when followed by a normal next observation. Overrides before dispatch exclude a
sample. Post-dispatch overrides also censor the predictive sample because the body
does not capture an observation at the exact interruption point, and the next
observation may include another controller's actions. PPO excludes the interrupted
rollout in either case. A generic terminal flag is
not interpreted as death; callers must explicitly identify an observed death.
When an explicit terminal death has no next observation, reward and death
evidence may still be learned, but health/hunger/movement deltas remain unknown
instead of being fabricated as zero. A normal run-end with a pending action is
censored and is not used as a zero-reward outcome.

This is an empirical conditional forecaster, not a causal simulator. In-game data
is observational and may contain confounding variables. It cannot tell us what
would have happened under a different action. The model is also intentionally
one-step and does not yet predict blocks, inventory, entity movement, crafting, or
long-horizon trajectories.

The model supports JSON-serializable state_dict/from_state_dict snapshots. It has
bounded context memory (default maximum 2,048 action/context buckets). The live
brain server persists it through `CognitiveRuntime`: the first eligible transition
is saved, subsequent world-model snapshots are batched across 16 transitions,
and dirty state flushes on transition boundaries, body disconnects, and server
shutdown. It is not a PPO input yet.

## Intrinsic motivation state

The module brain/motivation.py computes five signals:
- health_need: normalized shortfall from the observed maximum health value of 20,
- hunger_need: normalized shortfall from the observed maximum hunger value of 20,
- context_novelty: a diminishing signal for repeated coarse contexts,
- learning_progress: positive change when recent prediction error improves relative
  to a slower baseline,
- prediction_error: most recently observed mean absolute prediction error.

The novelty map is bounded. The brain server updates need/novelty signals from
each received observation and prediction-progress signals only when a prediction
has a corresponding attempted-action outcome. Motivation snapshots are batched
across 16 observations and flushed on transition, disconnect, and shutdown
boundaries. Missing sensors stay unknown rather than being silently replaced
with a false zero.

These are internal-state measurements, not action commands and not reward bonuses.
They do not contain entity threat tables, fleeing rules, automatic eating, or hidden
goal selection. The brain response exposes them as diagnostics, but they are not
yet appended to PPO's observation vector. A future experiment may use the fixed
cognitive feature adapter and compare it against the baseline after checkpoint
migration and controlled ablations.

## Tests and limitations

Focused tests cover context hashing, minimum support, model backoff, means and
uncertainty, exclusion of unexecuted actions, explicit death labeling, bounded
memory, state serialization, homeostatic signals, novelty decay, prediction
learning progress, and invalid-state handling.

Neither component has yet been evaluated for improved gameplay in live Minecraft.
The current research-branch PPO observation vector and checkpoint dimensions are
unchanged. The separate 261-feature adapter is prepared for a reviewed v11
migration, but no claim is made that the current policy has learned to use these
signals.
