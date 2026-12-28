# Cognitive Feature Schema v2

This document describes the fixed-width adapter in `brain/cognitive_features.py`.
It is a port-ready representation of motivation and empirical outcome
information. It is not currently appended to the PPO observation encoder.

## Schema

- Schema version: 2
- Feature count: 261
- Values: finite floats normalized to [0, 1]
- Fingerprint: `COGNITIVE_FEATURE_SCHEMA_SHA256`
- The schema is a fixed order and must not be inferred from dictionary iteration.

The first 8 values encode:
1. health need
2. health-need-known mask
3. hunger need
4. hunger-need-known mask
5. context novelty
6. learning progress
7. scaled prediction error
8. prediction-error-known mask

The remaining 253 values contain 11 features for each of the 23 policy actions,
including `attack_entity`, in their shared action-vocabulary order:
- prediction evidence mask
- support confidence
- expected reward
- reward uncertainty
- expected health change and its known mask
- expected hunger change and its known mask
- observed death probability
- expected movement distance and its known mask

When the world model has insufficient evidence, the corresponding action block is
all zeros. Missing sensors have explicit known masks where applicable.

## Behavior and safety boundary

The encoder only transforms data. It does not:
- select an action or goal;
- change reward;
- override, block, or force a policy decision;
- mutate the world model or motivation state;
- create causal claims from observational predictions.

A learned policy may eventually decide how to use these features, but that must be
established through training and controlled evaluation.

## Required integration into v11

Do not simply append these values to the research branch's older encoder.

When porting to the newer local v11 checkout:
1. Verify the current observation schema and checkpoint dimensions.
2. Append exactly 261 values using `append_cognitive_features` and the matching
   schema version/fingerprint returned by this module.
3. Bump the observation schema and checkpoint/model version.
4. Migrate existing first-layer weights by preserving every existing column and
   zero-initializing the new 261-column tail.
5. Test migration using disposable checkpoint copies.
6. Run the complete Python and Node suites.
7. Use ablation runs to check whether the policy actually uses the features.
8. Keep the old checkpoint and database backups until integration and evaluation
   have passed.

No checkpoint or existing observation dimensions are changed by adding this
adapter module alone.


## First-layer weight migration primitive

`expand_first_layer_weight(weight, expected_input_size=...)` returns a new
2-D tensor with the existing weight columns copied exactly and the 261-column
cognitive tail initialized to zero. It keeps the source tensor's dtype and device
and does not mutate the original weight.

This helper only expands one matrix. The integration must still update every
checkpoint/observation schema field, verify the exact first-layer parameter key,
preserve all other model parameters, and run migration tests on a disposable copy.
