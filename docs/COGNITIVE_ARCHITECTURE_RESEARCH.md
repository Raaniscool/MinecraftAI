# MINEBRAIN Cognitive Architecture Research

**Status:** Research and architecture audit complete; no behavioral implementation is included in this document's branch.
**Audited snapshot:** \`feature/diagnostic-recorder-20261231\` at \`4f39cafd2b54f7856a2726ea704ed6a8d8de65ed\`.
**Research branch:** \`research/cognitive-architecture-20261231\`.

## Executive conclusion

MINEBRAIN already has useful building blocks for perception, reinforcement learning, working/episodic/semantic memory, curiosity, internal-state signals, and an empirical outcome predictor. The key gap is that these parts are not yet integrated into a temporally aware, predictive decision process.

The current policy is a small feed-forward actor-critic. It maps one encoded observation to an action distribution and samples one action. It does not carry a learned recurrent state between decisions, predict how candidate actions change the local world, or compare multi-action futures before acting.

There is also an important distinction between the existing "world model" and the model needed for planning: the current component is a one-step statistical forecaster of a few scalar outcomes. It is useful for measuring prediction error, but it is not a simulator of Minecraft state transitions and it does not influence the action decision.

**Recommendation:** develop a compact, recurrent, model-based actor-critic in isolated experiments. First add reliable temporal state and a real action-conditioned transition predictor. Only after both are independently validated should a shallow, uncertainty-aware planner be integrated into the policy's decision path. Keep the current v13 policy as a preserved baseline. Do not add hand-written escape logic, survival priorities, scripted subgoals, or autonomous behavior selectors.

---

## 1. Audited current architecture

The statements below describe the inspected source snapshot, not guaranteed current runtime behavior after future changes.

### 1.1 Policy and action selection

Relevant files: \`brain/model.py\`, \`brain/agent.py\`, \`brain/encoder.py\`, \`brain/actions.py\`.

- Observation schema version 10 encodes 860 numeric inputs in the inspected v13 branch.
- The shared action vocabulary contains 37 discrete actions, with conditional heads for action parameters such as target indices and inventory slots.
- \`ActorCritic\` uses a feed-forward trunk with two 64-unit linear layers and Tanh activations, then separate action, parameter, and value heads.
- \`BrainAgent.choose_action\` encodes the current observation, runs one forward pass, applies availability masks, and samples from categorical distributions.
- There is no recurrent hidden state in \`ActorCritic\` or \`choose_action\`; the policy does not receive its previous selected action as a dedicated temporal input.
- Dynamic action masks validate available operations and valid targets. They are not intended to rank goals or decide which behavior is best.

PPO does use transition order when calculating generalized advantage estimates, but that is not the same as a recurrent policy. Its update batches individual state/action transitions through the feed-forward network. The default rollout size in the inspected implementation is 32 transitions.

### 1.2 Existing memory

Relevant files: \`memory/cognitive.py\`, \`memory/consolidation.py\`, \`memory/semantic.py\`, \`memory/agent_transfer.py\`, \`brain/encoder.py\`.

There is a bounded working set of 16 observations. Each in-memory entry is a compact summary containing the sequence, visible entity type IDs, normalized health and hunger, and selected risk-context cues. It is not a full replay of the last 16 observations or a learned sequence representation.

The current policy receives 42 memory features: ten summary features and four features for each of up to eight visible entities. These include learned entity/context outcome associations and selected episodic-recall statistics.

The memory system also retrieves richer consolidated episodes, semantic associations, and transferred memories. In the inspected implementation these richer records are exposed as descriptive context/diagnostics rather than being fully encoded into the policy's fixed observation vector.

This is a useful separation of responsibilities, but it does not yet give the policy a learned representation of "what I was trying, what changed, and what I should try next."

### 1.3 Existing world model

Relevant files: \`brain/world_model.py\`, \`brain/cognitive_runtime.py\`, \`memory/cognitive_state.py\`, \`docs/WORLD_MODEL_AND_MOTIVATION.md\`.

The existing \`TransitionOutcomeModel\` maintains online running statistics for:

- reward,
- health change,
- hunger change,
- horizontal movement distance,
- explicit death frequency.

It groups observations using a coarse context derived from dimension, biome, health/hunger bands, and nearby entity identity. It predicts from action/context buckets when support is sufficient, falling back to broader action and global averages.

Important limits:

- The model does not predict the next local block arrangement, inventory, position vector, entity positions, or full next observation.
- The prediction is conditioned on the action name, not the complete action plus target parameters.
- It is a one-step empirical predictor, not a learned transition simulator.
- Its own documentation correctly states that these are observational associations, not causal effects.
- In \`brain/server.py\`, the policy selects its action first; the runtime then asks the model for a prediction of that already-selected action. The prediction is attached to diagnostics and compared with the real outcome later. It is not used to compare alternatives or select the action.

So the current model can help answer "how well did this simple forecast match the outcome?" It cannot currently answer "what would likely happen if I broke this block instead of jumping, and what could I then do next?"

### 1.4 Motivation and curiosity

Relevant files: \`brain/motivation.py\`, \`src/curiosity.js\`, \`src/body_agent.js\`, \`brain/encoder.py\`.

The motivation state tracks normalized health need, hunger need, context novelty, prediction error, and a learning-progress estimate. The server exposes these as cognitive diagnostics. The current observation encoder does not encode the \`cognitive_signals\` object, so those values are not currently direct PPO policy inputs.

The curiosity system remembers newly encountered block, entity, item, and environment-pattern types and maintains a bounded queue of questions. The policy can select an \`investigate\` target, but the current body handler records attention to that question. Selecting it does not itself perform a scientific experiment or establish an answer. The policy must still choose subsequent world actions.

### 1.5 Current learning objective

Relevant file: \`brain/rewards.py\`.

The current exploration reward combines a new 4-by-4 horizontal cell bonus with a small per-step cost, health/hunger costs, low-health/low-hunger state costs, a death penalty, and measured movement-stall feedback.

That objective rewards exploration and discourages some damaging or unproductive outcomes. It does not explicitly label "escape this hole" as a task. This matters: a world model can predict outcomes, but it cannot decide what counts as a good future without an objective or value signal.

For the first obstacle benchmark, escape success should be computed by an external evaluator and kept out of the policy observation/reward. This lets us test whether the existing exploration objective and learned value function make escape instrumentally useful. A separate goal-conditioned experiment can later provide an explicit goal signal, but its results must not be mixed with the unprompted benchmark.

### 1.6 Execution boundary

Relevant files: \`src/body_agent.js\`, \`src/block_autonomy.js\`, \`src/crafting_autonomy.js\`, \`brain/actions.py\`, \`docs/NEURAL_POLICY_AUTHORITY.md\`.

The architecture must preserve this rule:

- The policy or integrated brain planner selects the action and its target.
- Perception reports available facts and affordances.
- Memory provides retrieved experience.
- The learned model forecasts possible consequences.
- Execution adapters validate and carry out the selected operation.
- Telemetry records what happened.

An adapter may implement the low-level steps required to complete an explicitly selected operation. It must not invent a new goal, silently select a different target, take over movement, or switch to an independently chosen behavior. If another decision is required, MINEBRAIN should receive another observation and make another decision.

---

## 2. What a more capable brain needs

The proposed architecture has four interacting capabilities. They are not four independent controllers.

### A. Temporal belief state

A single observation does not always explain the current situation. For example, one frame showing a wall nearby does not tell the policy whether it just tried to walk through the wall, whether it recently broke a block, or whether a previous placement failed.

A compact recurrent layer can maintain a learned state from a sequence of observations and action outcomes:

\`h_t = GRU(h_{t-1}, [e(o_t), e(a_{t-1}), e(outcome_{t-1})])\`

Here:

- \`o_t\` is the current observation,
- \`a_{t-1}\` is the previous policy-selected action and its arguments,
- \`outcome_{t-1}\` is the observed execution/result information,
- \`e\` represents compact encoders,
- \`h_t\` is a learned internal state.

This is not a scripted plan or a hand-written memory list. The recurrent state is learned from sequences and can summarize information useful for the next decision.

**Implementation implication:** recurrent PPO must train on ordered sequence chunks with correct hidden-state handling, episode-boundary masks, and sequence-aware minibatches. It is not correct to add a GRU only at inference time while continuing to train as if every observation were independent.

### B. Action-conditioned predictive model

The next model should learn from actual transitions:

\`(observation_t, action_t, action_parameters_t) -> predicted_observation_{t+1}\`

It should begin with a compact, structured prediction target rather than trying to generate every field in the 860-feature vector.

Recommended first prediction targets:

- relative player position and velocity change,
- local body-centered block occupancy/change around the player,
- whether an observed target block disappeared or changed,
- inventory count and selected-slot changes,
- health and hunger changes,
- nearby-entity count/type/relative-position changes,
- whether the requested operation was actually attempted and whether the outcome is known.

The local block-change target is important for obstacle reasoning. A predictor that only forecasts health and movement cannot learn the useful consequence of opening a passage through a wall.

The model should consume the full selected action, including target and placement parameters. Two \`break_block\` actions against different targets are not the same transition.

Train only from transitions with trustworthy execution provenance. A policy action that was never dispatched is not an environment transition. An action interrupted by another controller without an interruption-time observation has a censored outcome and must not be treated as a normal completed transition. Failed-but-attempted actions are still valid evidence of what happened when that action was attempted.

The predictor should report uncertainty or support. A forecast with little evidence must not be treated as a reliable fact.

### C. Integrated multi-step planning

Once the model can predict short-term state changes reliably, the brain can evaluate short candidate sequences before acting.

A practical first version is a small beam search inside the brain's decision path:

1. The learned policy provides candidate action/parameter proposals and their probabilities.
2. The learned transition model predicts the next abstract state and reward for each proposal.
3. The same process expands a small number of plausible next actions for a short horizon.
4. A learned value estimate evaluates the end of each imagined sequence.
5. The integrated policy/planner selects the first action of the best-supported sequence.
6. MINEBRAIN executes only that first action, receives a real observation, updates its belief state, and plans again.

This is a planning operation performed by MINEBRAIN's own decision architecture. It is not a second scripted controller. The policy's learned distribution supplies proposals; the learned model supplies forecasts; the learned value function supplies longer-term evaluation. The search procedure does not contain rules such as "if trapped, break the wall."

Start with a shallow horizon and a small proposal width. Keep model uncertainty visible and limit the influence of low-confidence imagined futures. Replanning after every real observation reduces dependence on a long open-loop plan.

Do not initially train PPO on imagined transitions. First validate the model as a predictor and use it for bounded lookahead only. Synthetic experience can later be studied as a separate Dyna-style experiment, with a strict distinction between real and imagined data.

### D. Learned temporal abstraction

Only after primitive decisions and short-horizon prediction are working should MINEBRAIN learn longer-lived skills or options.

An option is a temporally extended behavior with an initiation condition, an internal policy, and a termination condition. The research question for MINEBRAIN is whether these can be learned as useful reusable skills rather than written as scripts.

Examples of the kind of abstraction to study include "reach a more open region" or "obtain access to a resource." These are research examples, not proposed hard-coded behaviors. The eventual high-level intent, low-level actions, and termination decision must all be learned and evaluated.

---

## 3. Recommended development sequence

Do not combine all changes into one large model update. Each phase should have its own branch, tests, checkpoint lineage, and benchmark report.

### Phase 0 — Establish a trustworthy baseline

- Preserve the current v13 checkpoint and source commit.
- Export diagnostic bundles for existing runs.
- Confirm whether each run loads a trained v13 checkpoint or only the migrated baseline; do not infer this from the existence of a checkpoint filename.
- Run the obstacle benchmark described in \`PROBLEM_SOLVING_BENCHMARK.md\` with fixed world layouts and repeated trials.
- Record the current policy's action distributions, repeated actions, success rates, and decision counts.

### Phase 1 — Recurrent policy experiment

- Add a small GRU-based actor-critic variant, initially keeping the hidden state compact (for example, 64 or 128 units).
- Include previous action identity/arguments and observed execution outcome in the recurrent input.
- Rework PPO collection and updates to use ordered sequence segments, initial hidden states, valid-step masks, and reset masks.
- Test hidden-state reset behavior for respawn, true episode end, reconnect, and interrupted/censored transitions.
- Keep v13 unchanged. Use a new checkpoint/model version for the recurrent experiment.
- Compare feed-forward and recurrent agents with equivalent environment exposure and evaluation layouts.

**Gate:** the recurrent model must demonstrate correct sequence handling and a measurable advantage on tasks where recent history matters. A larger network alone is not a success criterion.

### Phase 2 — Predictive transition model

- Keep the existing scalar empirical predictor for compatibility and diagnostic comparison.
- Train a new action-conditioned model on real, attempted transitions.
- Start with local block changes, player motion, inventory deltas, health/hunger deltas, and outcome-known flags.
- Store training provenance and model version separately from policy checkpoints.
- Measure one-step prediction accuracy, calibration, and performance on held-out layouts.
- Evaluate model quality by action family and by target-parameter type; a high global average can hide failure on block placement or breaking.

**Gate:** demonstrate that the model predicts unseen transitions better than simple persistence/global baselines, with uncertainty rising on unfamiliar states. Do not let it plan yet if block-change prediction is unreliable.

### Phase 3 — Shallow integrated planning

- Integrate a small, bounded search into the brain's action-selection path.
- Use policy probabilities for proposals and learned value estimates for sequence evaluation.
- Score predicted reward/value over short sequences and expose all forecasts, uncertainty, and chosen sequence in diagnostic records.
- Execute only the first action and replan from the next real observation.
- Compare planner enabled/disabled using the same frozen model, policy, layouts, and random seeds.
- Include a planner-off mode that must exactly reproduce the policy-only decision path.

**Gate:** planning must improve held-out task performance without unacceptable latency, model exploitation, or repeated ineffective action loops.

### Phase 4 — Learned subgoals and temporal abstraction

- Study goal-conditioned and option-based policy structures.
- First determine how MINEBRAIN forms or receives a goal representation; prediction alone does not create an objective.
- Learn subgoal representations, option policies, and termination from experience rather than defining Minecraft-specific scripts.
- Preserve a primitive-action fallback that is still selected by the brain, not an external controller.
- Evaluate whether learned options improve long-horizon behavior rather than merely reducing the number of visible decisions.

### Phase 5 — Carefully bounded model-based learning

Only after prediction quality and planning benefit are established, compare real-only learning with a Dyna-style model-assisted variant. Imagined transitions must be tagged as imagined, excluded from real-world evidence counts, and prevented from silently replacing actual outcomes. The proportion of synthetic updates must be explicit and ablated.

---

## 4. Experiments and scientific controls

Use the problem-solving benchmark document as the first evaluation suite.

Required comparisons:

1. Current feed-forward v13 baseline.
2. Recurrent policy without a predictive planner.
3. Predictive model trained and evaluated without influencing decisions.
4. Recurrent policy plus integrated planner.
5. Relevant ablations with persistent memory disabled or reduced, where safe and technically valid.

Keep fixed between comparisons:

- world version and relevant server settings,
- spawn and layout definitions,
- training exposure,
- reward definition,
- action/observation schema,
- evaluation-time exploration setting,
- maximum decision budget,
- checkpoint and source hashes.

Use separate training layouts and held-out evaluation layouts. Do not report training-map success as generalization.

A result should be called an improvement only when it is repeatable across multiple trials and held-out variants. Preserve unsuccessful attempts; they are evidence.

---

## 5. Risks and engineering constraints

### Model error compounds over imagined steps

A one-step predictor can be useful while its multi-step rollout is wrong. Start shallow, track uncertainty, compare predicted and actual transitions at every step, and replan after each real observation.

### The model can learn correlations rather than interventions

Historical transitions are generated by the current policy. Some actions may only be attempted in certain contexts. The predictor may confuse correlation with what an action itself caused. Track action coverage, use controlled test variants, and keep predictive claims separate from causal claims.

### Recurrent PPO is not a plug-in layer

The hidden state used to select an action must match the state used to calculate training log probabilities. Sequence segmentation, truncated backpropagation, episode resets, and padding masks need tests. Otherwise the training algorithm may optimize a different policy than the live one.

### Checkpoint compatibility

Do not overwrite v13 or attempt an unreviewed in-place shape migration for a new recurrent architecture. Keep the old checkpoint files intact and introduce a separate model/checkpoint version and explicit migration policy.

### Compute budget

The first experiments should remain CPU-friendly. A modest GRU and a small number of short model rollouts are more realistic initial targets than implementing full DreamerV3 or MuZero. Measure inference latency and memory before increasing model size or search width.

### The reward does not define every desired skill

The current exploration reward can encourage movement into new regions, but it does not provide a direct label for every problem. Distinguish unprompted instrumental problem-solving from a separate goal-conditioned experiment. Never claim that a planner learned a goal when the experiment supplied the answer.

---

## 6. Non-negotiable decision-authority rules

- No scripted fleeing, automatic escape behavior, or survival priority system.
- No hidden movement override or automatic target replacement.
- No hard-coded rule that maps a specific environment pattern to an action.
- Action masks may validate affordances and parameter legality, but must not rank or choose behavior.
- The learned policy and its integrated predictive planning process remain the decision-maker.
- Low-level adapters may execute a selected operation, but may not invent a new goal or independent sequence.
- If another meaningful decision is needed, request a new observation and let MINEBRAIN decide again.
- Every proposed architecture change must include an audit of new control paths and tests proving that the decision boundary remains intact.

---

## 7. Research references

These papers provide useful architectural foundations. They are references for ideas to evaluate, not instructions to copy wholesale.

1. **DreamerV3 — Mastering Diverse Domains through World Models** (Hafner et al., 2023). Learns a world model and improves behavior using imagined futures; the paper also reports Minecraft diamond collection. Its full method is much more ambitious than the proposed first CPU experiment. [arXiv:2301.04104](https://arxiv.org/abs/2301.04104)
2. **MuZero — Mastering Atari, Go, Chess and Shogi by Planning with a Learned Model** (Schrittwieser et al., 2020). Combines learned model predictions with tree search and value/policy estimates. It demonstrates how a learned model can support planning without a hand-supplied transition model. [Nature, 2020](https://www.nature.com/articles/s41586-020-03051-4)
3. **Deep Recurrent Q-Learning for Partially Observable MDPs** (Hausknecht and Stone, 2015). Studies recurrent state representations that integrate information over observation sequences. [arXiv:1507.06527](https://arxiv.org/abs/1507.06527)
4. **Between MDPs and semi-MDPs: A Framework for Temporal Abstraction in Reinforcement Learning** (Sutton, Precup, and Singh, 1999). Formalizes options as temporally extended, closed-loop behaviors with termination. [Artificial Intelligence, 1999](https://doi.org/10.1016/S0004-3702(99)00052-1)
5. **Integrated Architectures for Learning, Planning, and Reacting Based on Approximating Dynamic Programming** (Sutton, 1990). Introduces Dyna-style integration of real interaction, learning, and planning with a learned model. [ICML anthology](https://mlanthology.org/icml/1990/sutton1990icml-integrated/)

---

## 8. What this research does and does not establish

This audit identifies a concrete architecture gap and a staged research plan. It does not establish that the current agent has learned general problem-solving, that the existing empirical predictor is a full world model, or that a recurrent/planning upgrade will necessarily improve performance.

No policy code, checkpoint, database schema, body action, reward, or runtime behavior was changed by this research document. Implementation should begin only after the baseline benchmark and the relevant architecture tests are in place.
