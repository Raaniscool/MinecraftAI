# MINEBRAIN Problem-Solving Benchmark

**Status:** Benchmark specification plus a read-only diagnostic ZIP analyzer (`memory/problem_solving_benchmark.py`). In-world layout creation and evaluator labels remain external; no obstacle evaluator or policy behavior is implemented.
**Companion design:** [Cognitive Architecture Research](COGNITIVE_ARCHITECTURE_RESEARCH.md).

## Purpose

The benchmark measures whether MINEBRAIN can independently discover, repeat, and transfer solutions to environmental obstacles. It is designed to distinguish:

- random or weakly directed action exploration,
- repeating a previously successful action,
- learning an action/outcome association,
- planning a short sequence of actions,
- generalizing a learned strategy to a different layout.

A single successful escape is an observation, not proof of general problem-solving. The benchmark uses repeated trials, held-out layouts, frozen checkpoints, and action/outcome recordings.

## Core experimental rule

The evaluator may know the obstacle boundary and whether the player escaped. The policy must not receive those labels as observations, action masks, scripted rewards, or hidden control signals during the unprompted benchmark.

The standard unprompted benchmark uses the same policy observation and reward definition as the regular exploration experiment. The evaluator records success independently. A separate goal-conditioned benchmark may later provide an explicit goal representation, but results from that track must be reported separately.

Do not add a scripted "escape" behavior, automatic block breaking, automatic block placement, or a rule that recognizes a hole and chooses an action. The purpose is to measure the brain, not a hand-built solution.

---

## 1. Benchmark tracks

### Track A — Unprompted obstacle solving

- Use the existing policy observation and current reward configuration.
- Do not tell the agent that it is trapped or provide the exit location.
- Do not add escape-specific reward.
- The evaluator records whether the player leaves the obstacle region.
- Keep action availability masks limited to validating operations and targets.

This track asks whether the agent's learned exploration/value objective makes it discover and use a route out.

### Track B — Goal-conditioned problem-solving (future experiment)

- Provide a generic goal representation, such as a target region or desired state.
- Do not encode the solution path or recommend which blocks/actions to use.
- The learned policy/planner must still choose all actions.
- Compare this track separately from Track A.

This track asks whether the architecture can plan when the objective is known. It does not prove autonomous goal discovery.

### Track C — Transfer and retention

- Train or expose the agent to a subset of obstacle layouts.
- Evaluate on held-out dimensions, shapes, block types, and starting inventories.
- Test both with and without retained long-term memory where the experiment permits.
- Keep the evaluation checkpoint frozen so a sequence of test trials does not silently change the policy.

This track asks whether learned experience carries to unfamiliar but related situations.

---

## 2. Scenario suite

Build a small collection of reproducible layouts. Use fixed coordinates, world seed, block materials, inventory, spawn position, and server version for each layout. Store the layout definition with the diagnostic export or its manifest.

| ID | Scenario | What it tests |
|---|---|---|
| PS-00 | Open-ground movement control | Confirms that ordinary movement and observation work before interpreting obstacle failures |
| PS-01 | Repeated two-block hole | Reproduces the observed scenario and measures repeatability |
| PS-02 | Held-out hole shapes and dimensions | Tests whether behavior transfers beyond the exact familiar geometry |
| PS-03 | Obstacle with more than one possible exit route | Tests whether the agent can discover different valid solutions |
| PS-04 | Placement-relevant obstacle variant | Tests whether block placement can become useful through learning, without teaching a placement sequence |
| PS-05 | Open area with nearby breakable blocks | Control condition for detecting indiscriminate block breaking |
| PS-06 | Different block materials and starting inventory | Tests sensitivity to available resources and interaction outcomes |

For PS-02 through PS-06, create multiple layouts and keep some out of training. Do not let layout IDs or evaluator labels enter the policy observation.

Do not use a scenario where the only way forward depends on a body adapter secretly performing several unrequested actions. A multi-step route must remain a sequence of decisions made by MINEBRAIN, unless a single primitive action itself has a normal low-level execution sequence.

### Evaluator definition

For each layout, define before the trial:

- obstacle footprint,
- surrounding ground or exit boundary,
- spawn point,
- valid escaped region,
- maximum decision budget,
- trial timeout,
- reset conditions.

The evaluator should report escape success as a boolean plus the decision index and timestamp of the first successful exit. It must not send this result to MINEBRAIN in Track A.

---

## 3. Trial protocol

### Baseline repeatability

1. Freeze and hash the current v13 checkpoint and source commit.
2. Snapshot the pre-test memory/database state and record the snapshot hash.
3. Create the exact PS-01 world layout.
4. Run at least 20 independent trials. Each strictly independent baseline trial must start from the same policy checkpoint and the same pre-test memory snapshot, using an isolated database copy so earlier test trials cannot teach later ones.
5. Use recorded random seeds and unique run/trial IDs. Preserve the complete diagnostic data from every trial, including failures.
6. Repeat on at least one held-out layout before drawing a generalization conclusion.

Do not reuse a single evolving memory database for the independent baseline trials. That would turn a repeatability test into an uncontrolled learning experiment. The separate learning-over-repetition track below is where retained memory and ongoing learning should be allowed to change between attempts.

The first 20 trials are a starting measurement, not a universal statistical guarantee. Increase the sample count if the results are noisy or if the decision is important.

### Learning-over-repetition experiment

Run a separate training series where MINEBRAIN can retain its normal learning and memory between attempts.

- Record the checkpoint hash and training update count at each evaluation point.
- Periodically copy the current checkpoint to a frozen evaluation checkpoint.
- Evaluate the frozen copy on both familiar and held-out layouts.
- Do not evaluate a changing policy and describe the differences as a controlled A/B comparison.
- Keep the world/layout reset separate from agent memory reset; record which one occurred.

This separates "it improved because it learned" from "this run happened to sample a better action."

### Architecture comparison

Use equal real environment-transition budgets, not just equal wall-clock training time.

| Variant | Description |
|---|---|
| A | Current feed-forward v13 policy |
| B | Recurrent policy, no learned planner |
| C | Same recurrent policy with predictive model running in diagnostics only |
| D | Same recurrent policy with integrated short-horizon planning |
| E | Relevant memory ablation, if the implementation supports a clean and fair comparison |

The diagnostic-only predictor variant helps determine whether a predictive model is accurate without influencing behavior. Variant D then tests whether planning with that model contributes measurable benefit.

---

## 4. Measurements

### Primary task outcomes

- **Escape success rate:** successful trials divided by valid trials.
- **Decisions to escape:** policy decisions between spawn and first evaluator-confirmed exit.
- **Time to escape:** both Minecraft ticks and wall-clock duration.
- **Generalization gap:** performance difference between familiar and held-out layouts.

### Behavior and problem-solving indicators

- **Repeated-action rate:** how often the same action and target are selected again without a meaningful change in the observed state.
- **No-progress streak:** longest consecutive decision sequence without measurable movement toward an evaluator-defined open region or meaningful change to obstacle geometry. This metric is evaluator-only.
- **Action diversity:** distribution of chosen actions and targets, reported by scenario.
- **Strategy-switch latency:** number of decisions between a verified no-progress pattern and a different action/target choice.
- **Useful world changes:** block changes or placements that contribute to an exit route, measured by the evaluator after the fact. Do not reward them in Track A.
- **Resource cost:** blocks consumed, tool durability, and inventory changes.
- **Repeated failed attempts:** same target/action combinations with no observed change.

These are behavioral measurements. They do not by themselves prove that the agent understands the obstacle.

### Model and planner measurements (when implemented)

- Local block-change prediction accuracy.
- Position/velocity prediction error.
- Inventory-delta prediction accuracy.
- Calibration of predicted confidence versus actual accuracy.
- Prediction error by action family and target type.
- Number of candidate sequences evaluated per decision.
- Planning latency, peak memory, and timeout rate.
- Percentage of plans whose first predicted transition matches the observed transition within defined tolerances.

A high average prediction score must not hide failure on the exact action families used in the task.

---

## 5. Evidence required for claims

Use the following interpretation levels:

### Level 0 — Anecdotal success

One successful attempt. Record it, but make no learning or planning claim.

### Level 1 — Repeatable behavior

The same frozen policy succeeds repeatedly on the same layout. This shows repeatability, not necessarily transfer or learning.

### Level 2 — Context-sensitive behavior

The policy's action distribution changes between a trapped layout and an open-area control, and the difference is reproducible. This is evidence against indiscriminate action repetition, but it does not establish multi-step planning.

### Level 3 — Learning across attempts

A later frozen checkpoint performs better than an earlier checkpoint on comparable layouts, using equal evaluation conditions and retained training experience. This supports a learning claim.

### Level 4 — Transfer

Improvement also appears on held-out geometries/materials or resource configurations that were not used in the learning trials.

### Level 5 — Predictive multi-step planning

The model predicts relevant local state changes, the planner evaluates multiple action sequences, and enabling that planner improves held-out performance versus the same policy/model with planning disabled. Logs must show the proposed sequences, uncertainty, and actual first-step outcome.

Do not skip levels in reporting. For example, a Level 1 result must not be described as Level 5 intelligence.

---

## 6. Required diagnostic evidence

For every trial, retain:

- source commit and branch,
- model version and observation schema,
- policy checkpoint filename and SHA-256,
- world seed and layout ID,
- Minecraft/server and body versions,
- training/evaluation mode and random seed,
- reward configuration,
- initial inventory and player state,
- every full observation,
- every selected action and action parameters,
- action-attempt and execution-outcome events,
- transition rewards and reward components,
- checkpoint/update information,
- evaluator-only success and progress annotations in a separate file.

The diagnostic export must clearly distinguish agent-visible evidence from evaluator-only annotations. The evaluator must never mutate the observations passed to the policy.

If an action was not dispatched, it is not an action outcome. If a transition was interrupted or censored, label it as such. Preserve failed trials rather than dropping them from the dataset.

---

## 7. Interpretation traps

- Breaking blocks repeatedly may be random exploration, a learned association, or a deliberate plan. Action logs alone cannot distinguish these.
- Repeating a successful action on the exact same layout does not establish transfer.
- A policy can improve because of reward shaping without acquiring general problem-solving ability.
- A predictive model can exploit its own errors during planning; imagined success is not real success.
- A successful path may depend on a low-level adapter or manual intervention. Audit control events before attributing success to the brain.
- A longer runtime can produce more trials without making each decision smarter. Report environment transitions and policy decisions, not just elapsed time.
- Memory retention and policy learning are different. A stored episode is not proof that the policy can use it.

---

## 8. Acceptance criteria for the first benchmark implementation

The benchmark tooling is ready for use when it:

1. Creates or loads a deterministic layout from a versioned definition.
2. Runs a trial with no policy-visible escape labels in Track A.
3. Detects success using evaluator-only state.
4. Resets the environment without resetting or overwriting agent data unless specifically configured.
5. Records trial IDs and all configuration needed to reproduce the run.
6. Exports a machine-readable trial summary linked to the diagnostic ZIP.
7. Includes tests showing that evaluator annotations never enter policy observations, reward messages, or action masks.
8. Preserves failed and interrupted runs with explicit status labels.

No success-rate threshold is set before a baseline exists. First collect a trustworthy baseline, then pre-register the minimum improvement worth pursuing before comparing the new architecture.

## 9. Decision-authority check

Before accepting any benchmark or architecture implementation, inspect the full path from observation to decision to body execution.

The evaluator may score outcomes, but must not control behavior. Perception may report obstacle geometry, but must not recommend the exit. The planner may evaluate predicted sequences, but it must be integrated into MINEBRAIN's decision-making architecture and rely on learned policy/model/value components. The body may execute the selected primitive action, but must not complete the puzzle on its own.
