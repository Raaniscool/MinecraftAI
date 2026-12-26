# Predictive Outcome Model and Intrinsic Motivation Signals

This phase adds two small, independently testable cognitive components. Neither is
wired into the server's action selection or PPO reward yet.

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
coarse health/hunger bands, and up to eight visible entity registry IDs. Dimension
and biome are read from the body's nested environment object, with flat-field
compatibility. The model never uses the post-transition state to construct the
context used for that same sample.

The model rejects samples by default unless the caller explicitly confirms that
the policy action executed. A generic terminal flag is not interpreted as death;
callers must explicitly identify an observed death event. This prevents a normal
run termination from being mislabeled.

This is an empirical conditional forecaster, not a causal simulator. In-game data
is observational and may contain confounding variables. It cannot tell us what
would have happened under a different action. The model is also intentionally
one-step and does not yet predict blocks, inventory, entity movement, crafting, or
long-horizon trajectories.

The model supports JSON-serializable state_dict/from_state_dict snapshots. It has
bounded context memory (default maximum 2,048 action/context buckets). It is not
yet automatically persisted by the brain server.

## Intrinsic motivation state

The module brain/motivation.py computes five signals:
- health_need: normalized shortfall from the observed maximum health value of 20,
- hunger_need: normalized shortfall from the observed maximum hunger value of 20,
- context_novelty: a diminishing signal for repeated coarse contexts,
- learning_progress: positive change when recent prediction error improves relative
  to a slower baseline,
- prediction_error: most recently observed mean absolute prediction error.

The novelty map is bounded. Prediction-progress signals are updated only when a
caller supplies both a prediction and its observed outcome. Missing sensors stay
unknown rather than being silently replaced with a false zero.

These are internal-state measurements, not action commands and not reward bonuses.
They do not contain entity threat tables, fleeing rules, automatic eating, or hidden
goal selection. A later experiment may expose them to a policy and test whether
they improve behavior, but only after ablations against the existing baseline.

## Tests and limitations

Focused tests cover context hashing, minimum support, model backoff, means and
uncertainty, exclusion of unexecuted actions, explicit death labeling, bounded
memory, state serialization, homeostatic signals, novelty decay, prediction
learning progress, and invalid-state handling.

Neither component has yet been evaluated in live Minecraft. Neither is currently
included in the PPO observation vector. No checkpoint migration is required until
a separately reviewed integration adds inputs to the neural policy.
