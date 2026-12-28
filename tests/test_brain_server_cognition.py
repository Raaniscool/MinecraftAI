"""Tests for policy-action execution evidence consumed by cognitive learning."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from brain.server import (
    BrainServer,
    _build_cognition_payload,
    _record_policy_execution_evidence,
    _record_policy_override_evidence,
    _policy_transition_has_observed_outcome,
    _policy_transition_is_trainable,
    _finalize_disconnected_policy_rollout,
    _mark_run_interrupted,
    _merge_death_context,
    _terminal_event_has_observed_outcome,
)

from memory.store import open_database, record_message


def pending() -> dict:
    return {
        "observation_sequence": 12,
        "action_name": "move_forward",
        "policy_action_attempted": False,
    }


class PolicyExecutionEvidenceTests(unittest.TestCase):
    def test_unexpected_body_disconnect_closes_run_with_interruption_event(self):
        temp_dir = tempfile.TemporaryDirectory()
        connection = open_database(Path(temp_dir.name) / "memory.sqlite3")
        try:
            record_message(connection, {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": "disconnect-agent",
                "run_id": "disconnect-run",
                "sequence": 1,
                "sent_at_ms": 1_798_000_000_000,
                "payload": {"health": 20, "hunger": 20},
            })
            self.assertTrue(
                _mark_run_interrupted(connection, "disconnect-agent", "disconnect-run")
            )
            run = connection.execute(
                "SELECT status FROM runs WHERE agent_id = ? AND run_id = ?",
                ("disconnect-agent", "disconnect-run"),
            ).fetchone()
            self.assertEqual(run["status"], "completed")
            event = connection.execute(
                """
                SELECT payload_json FROM records
                WHERE agent_id = ? AND run_id = ? AND message_type = 'event'
                ORDER BY sequence DESC LIMIT 1
                """,
                ("disconnect-agent", "disconnect-run"),
            ).fetchone()
            payload = json.loads(event["payload_json"])
            self.assertEqual(payload["event_type"], "run_ended")
            self.assertTrue(payload["interrupted"])
            self.assertEqual(
                payload["reason"], "body_connection_closed_without_run_ended"
            )
            self.assertFalse(
                _mark_run_interrupted(connection, "disconnect-agent", "disconnect-run")
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM records WHERE agent_id = ? AND run_id = ?",
                    ("disconnect-agent", "disconnect-run"),
                ).fetchone()[0],
                2,
            )
        finally:
            connection.close()
            temp_dir.cleanup()

    def test_disconnect_rollout_finalizer_marks_boundary_and_discards_single_sample(self):
        calls = []

        class FakeAgent:
            def mark_rollout_boundary(self):
                calls.append("boundary")
                return True

            def flush_rollout(self, minimum_size=2):
                calls.append(("flush", minimum_size))
                return None

            def discard_partial_rollout(self):
                calls.append("discard")
                return 1

        result = _finalize_disconnected_policy_rollout(
            FakeAgent(),
            {"action_name": "move_forward"},
        )
        self.assertEqual(calls, ["boundary", ("flush", 2), "discard"])
        self.assertTrue(result["pending_action_censored"])
        self.assertTrue(result["boundary_marked"])
        self.assertEqual(result["discarded_samples"], 1)
        self.assertFalse(result["rollout_flushed"])

    def test_disconnect_rollout_finalizer_flushes_valid_batch(self):
        calls = []

        class FakeAgent:
            def mark_rollout_boundary(self):
                calls.append("boundary")
                return False

            def flush_rollout(self, minimum_size=2):
                calls.append(("flush", minimum_size))
                return {"update_count": 1.0}

            def discard_partial_rollout(self):
                calls.append("discard")
                return 0

        result = _finalize_disconnected_policy_rollout(FakeAgent(), None)
        self.assertEqual(calls, ["boundary", ("flush", 2)])
        self.assertFalse(result["pending_action_censored"])
        self.assertTrue(result["rollout_flushed"])
        self.assertEqual(result["discarded_samples"], 0)

    def test_server_flushes_agent_runtime_under_request_lock_on_disconnect(self):
        import threading

        calls = []

        class Runtime:
            def flush(self, connection):
                calls.append(("flush", connection))

        class ServerStub:
            agent_lock = threading.Lock()

            def get_cognitive_runtime(self, connection, agent_id):
                calls.append(("get", connection, agent_id))
                return Runtime()

        connection = object()
        server = ServerStub()
        BrainServer.flush_agent_cognitive_state(server, connection, "agent-7")
        self.assertEqual(calls, [
            ("get", connection, "agent-7"),
            ("flush", connection),
        ])

    def test_ppo_requires_actual_dispatch_as_well_as_no_override(self):
        item = pending()
        item["policy_trainable"] = True
        self.assertFalse(_policy_transition_is_trainable(item, False))
        self.assertTrue(_policy_transition_is_trainable(item, True))

        item["policy_trainable"] = False
        self.assertFalse(_policy_transition_is_trainable(item, True))

    def test_ppo_gate_rejects_missing_or_invalid_pending_state(self):
        self.assertFalse(_policy_transition_is_trainable(None, True))
        self.assertFalse(_policy_transition_is_trainable({}, True))
        item = pending()
        item["policy_trainable"] = True
        self.assertFalse(_policy_transition_is_trainable(item, 1))

    def test_death_context_refreshes_damage_and_effect_sensors_without_overwriting_health(self):
        previous = {
            "health": 1.0,
            "hunger": 3,
            "status_effects": [],
            "recent_damage_sources": [],
            "environment": {"block_below": "stone"},
        }
        payload = {
            "death_context": {
                "status_effects": [{"id": 17, "name": "hunger"}],
                "recent_damage_sources": [{
                    "name": "zombie", "entity_type_id": 54, "type": "mob"
                }],
                "environment": {"block_below": "lava"},
                "health": 0,
                "hunger": 0,
            }
        }
        merged = _merge_death_context(previous, payload)
        self.assertEqual(merged["health"], 1.0)
        self.assertEqual(merged["hunger"], 3)
        self.assertEqual(merged["environment"]["block_below"], "lava")
        self.assertEqual(merged["status_effects"][0]["name"], "hunger")
        self.assertEqual(
            merged["recent_damage_sources"][0]["name"], "zombie"
        )

    def test_only_explicit_death_is_an_observed_terminal_outcome(self):
        self.assertTrue(_terminal_event_has_observed_outcome("death"))
        self.assertFalse(_terminal_event_has_observed_outcome("run_ended"))
        self.assertFalse(_terminal_event_has_observed_outcome("kicked"))
        self.assertFalse(_terminal_event_has_observed_outcome("respawn"))

    def test_cognition_response_defaults_missing_memory_context_safely(self):
        payload = _build_cognition_payload(
            {"cognitive_signals": {"hunger_need": 0.5}},
            {},
            None,
        )
        self.assertEqual(payload["motivation"], {"hunger_need": 0.5})
        self.assertIsNone(payload["selected_action_prediction"])
        self.assertEqual(payload["memory"]["consolidated_memories"], [])
        self.assertEqual(payload["memory"]["semantic_associations"], [])
        self.assertEqual(payload["memory"]["transferred_memories"], [])
        self.assertEqual(
            payload["memory"]["transferred_semantic_associations"], []
        )
        self.assertEqual(
            payload["memory"]["death_experience"],
            {
                "observed_deaths": 0,
                "death_is_negative": False,
                "evidence_basis": "explicit_terminal_death_event",
            },
        )
        self.assertEqual(
            payload["memory"]["negative_experience"],
            {
                "observed_concepts": [],
                "evidence_basis": "observed_context_outcome_co_occurrence",
                "causal_claim_allowed": False,
            },
        )

    def test_cognition_response_preserves_all_available_memory_diagnostics(self):
        expected = {
            "consolidated_memories": [{"cluster_key": "k"}],
            "semantic_associations": [{"concept_a": "a", "concept_b": "b"}],
            "transferred_memories": [{"source_agent_id": "other"}],
            "transferred_semantic_associations": [{"source_agent_id": "other"}],
            "death_experience": {
                "observed_deaths": 2,
                "death_is_negative": True,
                "evidence_basis": "explicit_terminal_death_event",
            },
            "negative_experience": {
                "observed_concepts": [{"concept_key": "environment:block_below:lava"}],
                "evidence_basis": "observed_context_outcome_co_occurrence",
                "causal_claim_allowed": False,
            },
        }
        payload = _build_cognition_payload(
            {"cognitive_signals": {"context_novelty": 1.0}},
            expected,
            {"expected_reward": 0.5},
        )
        self.assertEqual(payload["memory"], expected)
        self.assertEqual(payload["selected_action_prediction"], {"expected_reward": 0.5})


    def test_early_attempt_event_marks_pending_before_action_outcome(self):
        item = pending()
        accepted = _record_policy_execution_evidence(
            item, "neural_action_attempted", {
                "source": "neural_policy", "attempted": True,
                "action_name": "move_forward", "observation_sequence": 12,
            },
        )
        self.assertTrue(accepted)
        self.assertTrue(item["policy_action_attempted"])

    def test_early_attempt_event_rejects_mismatched_or_untrusted_source(self):
        cases = [
            {"source": "manual", "attempted": True, "action_name": "move_forward", "observation_sequence": 12},
            {"source": "neural_policy", "attempted": True, "action_name": "attack_entity", "observation_sequence": 12},
            {"source": "neural_policy", "attempted": False, "action_name": "move_forward", "observation_sequence": 12},
            {"source": "neural_policy", "attempted": True, "action_name": "move_forward", "observation_sequence": 11},
        ]
        for payload in cases:
            item = pending()
            self.assertFalse(
                _record_policy_execution_evidence(item, "neural_action_attempted", payload)
            )
            self.assertFalse(item["policy_action_attempted"])

    def test_override_before_dispatch_excludes_predictor_and_ppo(self):
        item = pending()
        item["policy_trainable"] = True
        accepted = _record_policy_override_evidence(
            item, "control_override", {
                "observation_sequence": 12,
                "controller": "manual_user_command",
            },
        )
        self.assertTrue(accepted)
        self.assertFalse(item["policy_action_attempted"])
        self.assertFalse(_policy_transition_has_observed_outcome(item))
        self.assertFalse(item["policy_trainable"])

    def test_override_after_dispatch_keeps_attempt_but_censors_mixed_outcome(self):
        item = pending()
        item["policy_action_attempted"] = True
        item["policy_outcome_observed"] = True
        item["policy_trainable"] = True
        accepted = _record_policy_override_evidence(
            item, "control_override", {
                "observation_sequence": 12,
                "controller": "user_pause",
            },
        )
        self.assertTrue(accepted)
        self.assertTrue(item["policy_action_attempted"])
        self.assertFalse(_policy_transition_has_observed_outcome(item))
        self.assertFalse(item["policy_trainable"])

    def test_override_evidence_requires_matching_observation_sequence(self):
        item = pending()
        item["policy_trainable"] = True
        self.assertFalse(_record_policy_override_evidence(
            item, "control_override", {"observation_sequence": 11}
        ))
        self.assertFalse(item["policy_action_attempted"])
        self.assertTrue(item["policy_trainable"])

    def test_neural_outcome_requires_matching_sequence_action_and_source(self):
        item = pending()
        accepted = _record_policy_execution_evidence(
            item, "neural_action_outcome", {
                "source": "neural_policy", "success": True,
                "action_name": "move_forward", "observation_sequence": 12,
            },
        )
        self.assertTrue(accepted)
        self.assertTrue(item["policy_action_attempted"])

    def test_failed_but_attempted_neural_outcome_is_execution_evidence(self):
        item = pending()
        accepted = _record_policy_execution_evidence(
            item, "neural_action_outcome", {
                "source": "neural_policy", "attempted": True, "success": False,
                "action_name": "move_forward", "observation_sequence": 12,
            },
        )
        self.assertTrue(accepted)
        self.assertTrue(item["policy_action_attempted"])

    def test_action_explicitly_not_attempted_is_excluded(self):
        item = pending()
        accepted = _record_policy_execution_evidence(
            item, "neural_action_outcome", {
                "source": "neural_policy", "attempted": False, "success": False,
                "action_name": "move_forward", "observation_sequence": 12,
            },
        )
        self.assertTrue(accepted)
        self.assertFalse(item["policy_action_attempted"])

    def test_mismatched_or_untrusted_outcomes_are_ignored(self):
        cases = [
            {"source": "neural_policy", "success": True, "action_name": "move_forward", "observation_sequence": 11},
            {"source": "manual", "success": True, "action_name": "move_forward", "observation_sequence": 12},
            {"source": "neural_policy", "success": True, "action_name": "attack_entity", "observation_sequence": 12},
            {"source": "neural_policy", "success": 1, "action_name": "move_forward", "observation_sequence": 12},
            {"source": "neural_policy", "success": True, "action_name": "move_forward", "observation_sequence": True},
        ]
        for payload in cases:
            item = pending()
            self.assertFalse(
                _record_policy_execution_evidence(item, "neural_action_outcome", payload)
            )
            self.assertFalse(item["policy_action_attempted"])

    def test_direct_action_applied_event_requires_policy_identity_and_no_override(self):
        item = pending()
        payload = {
            "source": "neural_policy",
            "action_name": "move_forward",
            "policy_action_name": "move_forward",
            "safety_overridden": False,
            "attempted": True,
            "observation_sequence": 12,
        }
        self.assertTrue(_record_policy_execution_evidence(item, "action_applied", payload))
        self.assertTrue(item["policy_action_attempted"])

    def test_generic_action_applied_without_policy_identity_is_ignored(self):
        item = pending()
        payload = {
            "action_name": "move_forward",
            "success": True,
            "observation_sequence": 12,
        }
        self.assertFalse(_record_policy_execution_evidence(item, "action_applied", payload))
        self.assertFalse(item["policy_action_attempted"])

    def test_world_action_applied_requires_neural_source_and_exact_policy_action(self):
        item = pending()
        payload = {
            "source": "neural_policy",
            "action_name": "move_forward",
            "policy_action_name": "move_forward",
            "safety_overridden": False,
            "success": True,
            "observation_sequence": 12,
        }
        self.assertTrue(_record_policy_execution_evidence(item, "action_applied", payload))
        self.assertTrue(item["policy_action_attempted"])

    def test_failed_policy_world_action_is_still_recorded_as_attempted(self):
        item = pending()
        payload = {
            "source": "neural_policy",
            "action_name": "move_forward",
            "policy_action_name": "move_forward",
            "safety_overridden": False,
            "attempted": True,
            "success": False,
            "observation_sequence": 12,
        }
        self.assertTrue(_record_policy_execution_evidence(item, "action_applied", payload))
        self.assertTrue(item["policy_action_attempted"])

    def test_direct_action_with_override_is_not_accepted(self):
        item = pending()
        payload = {
            "action_name": "move_forward",
            "policy_action_name": "move_forward",
            "safety_overridden": True,
            "observation_sequence": 12,
        }
        self.assertFalse(_record_policy_execution_evidence(item, "action_applied", payload))
        self.assertFalse(item["policy_action_attempted"])


if __name__ == "__main__":
    unittest.main()
