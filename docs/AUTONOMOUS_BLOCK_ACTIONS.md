# Resource Perception and Block Actions

## Current policy path

Normal autonomous gameplay has no background block-gathering scheduler or symbolic resource selector. The body reports a bounded set of visible, supported resource blocks to the Python policy. Each candidate includes the block name and registry ID, category, position, distance, and whether the current inventory contains a compatible tool.

For the neural action `gather_resource`, the policy selects a candidate index. The body adapter rechecks that the same block is still present at the observed position, confirms that it remains in the supported catalog, and executes only that selected block break. It does not substitute a different resource, select a tool, or automatically navigate to or collect the resulting drop.

A stale or unavailable candidate is rejected and reported. The policy must decide what to do next from a later observation.

## Perception and execution limits

- Resource perception uses a finite, hand-maintained catalog of common blocks. Blocks outside the catalog are not yet offered to the policy.
- Candidate lists are bounded to eight entries to match the current policy parameter head. Candidate ordering and truncation can bias exposure; this is an observation limitation, not a learned preference.
- The adapter checks the target and verifies the block interaction outcome. It does not decide whether gathering that resource is useful.
- Item drops appear as nearby entities. The neural policy must choose its next movement or interaction action; there is no automatic post-break pickup in the neural path.
- The pathfinder is not started by a neural gather action. It is available only when an explicit manual command has supplied a destination.

## Explicit manual commands

Console commands such as `collect wood 8`, `collect stone 8`, or `collect dirt 8` are operator instructions. The body may search for the requested category, navigate to a candidate, and repeat bounded gather cycles to fulfil that instruction. This is a separate manual-control path. Its choices and outcomes are not examples of neural-policy learning.

Legacy symbolic resource-selection helpers remain only for this manual-command path and compatibility tests. They are never the normal autonomous policy's decision-maker. There is no `MINEBRAIN_AUTONOMY=blocks` runtime mode.

## Validation

Tests cover candidate construction, selected-target revalidation, protected blocks, tool affordances, block-break outcomes, and manual-command limits. These tests establish adapter behavior only. They do not show that MINEBRAIN has learned resource gathering. That requires training and held-out evaluation against a frozen baseline.
