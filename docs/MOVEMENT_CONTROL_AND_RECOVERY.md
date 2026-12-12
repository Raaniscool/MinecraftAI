# MINEBRAIN Movement Control and Recovery

## Purpose

MINEBRAIN has several independent sources of action: the neural policy, A* navigation, reactive safety overrides, and bounded world-action routines. This update makes locomotion ownership explicit and adds recovery when pathfinding stops making progress.

The objective is not to script a fixed behavior for every situation. MINEBRAIN's policy continues to choose actions; the runtime provides one active locomotion owner, rejects conflicting requests, and reserves overrides for situations the safety layer classifies as urgent.

## Movement ownership

`src/movement_authority.js` assigns a priority lease to the active locomotion controller:

| Controller | Priority | Role |
|---|---:|---|
| Neural policy | 40 | Short, bounded movement actions selected by the policy |
| Pathfinder | 60 | A* route execution while a navigation goal is active |
| Safety override | 90 | Reactive movement when the safety layer replaces an unsafe policy action |

Only the current lease holder may release its lease. This prevents a stale action timer from releasing a newer controller's ownership. Higher-priority controllers can preempt lower-priority ones. A* claims ownership before activating a route; it releases ownership when stopped, suspended, or when recovery is exhausted.

Bounded inventory, crafting, and interaction operations still use the existing exclusive `worldActionBusy` guard and stop navigation before executing. That guard remains distinct from locomotion ownership because those operations do not continuously steer the player.

The body records `movement_control_acquired`, `movement_control_released`, `movement_control_rejected`, and `movement_control_preempted`. A change-only `movement_control_state` event also summarizes the current owner, navigation target, active combat state, and nearby hostile count for the Dashboard event stream. Observations expose the current controller and whether pathfinding is active.

## Navigation recovery

The navigator checks player position during normal observation cycles. Because its goals are horizontal X/Z destinations, progress is horizontal movement of at least 0.18 blocks; vertical bobbing or jumping in place does not count. If a goal remains active but the player has not made that progress for 5.5 seconds, it records `navigation_stuck_detected` and retries the same goal.

There are at most two recovery attempts:

1. Replan the same target using the existing conservative movement profile.
2. Reconfigure the pathfinder with parkour and sprinting enabled, then replan the same target.

Recovery does not enable block digging, scaffolding/tower building, or drops greater than one block. Lava, fire, and hostile-entity avoidance remain in place. Movement progress resets the retry count and returns the movement profile to its normal conservative configuration. Repeated A* `noPath` and `timeout` results use the same bounded retry budget.

After recovery is exhausted, the navigator clears its target, releases pathfinder ownership, and records `navigation_goal_failed` with `stuck_timeout`, `no_path`, or `timeout`. This gives the policy an opportunity to select a different action instead of leaving A* in control indefinitely.

## Hostile encounters

A successful policy-selected attack starts a short-lived combat-engagement state. While that state is active, ordinary proximity-based evasion no longer cancels movement merely because a hostile is close. Before an engagement is established, two or more hostiles within 4.5 blocks trigger a group-pressure retreat unless the policy selects an attack. The safety layer can still interrupt an active engagement for immediate contact, critical health, or a low-health group encounter.

The state remains active while hostiles continue to be observed, and ends after three seconds with no hostile detected. It is exposed in observations and recorded through `combat_engagement_started` and `combat_engagement_ended`.

When MINEBRAIN selects a recognized weapon for an attack, the weapon remains equipped during the encounter instead of being swapped back to a previous mining tool after every strike. This avoids repeated equip/restore oscillation. A successful API attack request is still not proof that damage was dealt; the current combat event reports `damage_confirmed: false` until reliable target-health or entity-disappearance verification is implemented.

## Bounded no-route behavior

If the short-range safety scan cannot find any usable direction, it no longer converts the situation into an indefinite idle response. It issues a six-tick jump probe, records the reason, and lets the next observation reassess the surroundings. This is a limited recovery attempt, not proof that an escape route exists.

## Validation and remaining limits

Automated tests cover controller priority and stale leases, A* no-progress recovery, no-path and timeout retries, recovery-mode boundaries, combat-engagement hysteresis, emergency retreat, and bounded jump probes.

The tests cannot establish how Mineflayer behaves against every real block layout or mob group. Live testing is still required in the user's Minecraft 1.21.11 world. In particular:

- Test a one-block obstacle, narrow passage, corner, and a genuinely enclosed area.
- Test one hostile and a group with a diamond sword, including a low-health case.
- Confirm that the sword stays equipped throughout an engagement.
- Inspect movement-controller and navigation-recovery events if MINEBRAIN remains stationary.

This is a control and recovery milestone, not a claim that MINEBRAIN has learned general combat or universal navigation.
