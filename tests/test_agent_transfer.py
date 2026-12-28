"""Tests for provenance-preserving cross-agent memory transfer."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from memory.agent_transfer import (
    export_memory_bundle,
    import_memory_bundle,
    initialize_transfer_schema,
    retrieve_transferred_memories,
    retrieve_transferred_semantic_associations,
)
from memory.consolidation import initialize_consolidation_schema
from memory.semantic import initialize_semantic_memory_schema
from memory.store import open_database, record_message


class AgentTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "transfer.sqlite3")
        self.create_agent("agent-source")
        self.create_agent("agent-target")
        initialize_consolidation_schema(self.connection)
        initialize_semantic_memory_schema(self.connection)
        self.connection.execute(
            """
            INSERT INTO semantic_associations(
                agent_id, concept_a, concept_b, support_count, distinct_run_count,
                distinct_context_count, first_seen_ms, last_seen_ms, evidence_label,
                causal_claim_allowed, updated_at
            ) VALUES (?, ?, ?, 6, 4, 2, 100, 500,
                      'repeated_observed_association', 0, ?)
            """,
            (
                "agent-source",
                "entity:zombie",
                "item:iron_ingot",
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.execute(
            """
            INSERT INTO consolidated_memory_clusters(
                agent_id, cluster_key, episode_count, score_sum, reward_sum,
                health_loss_sum, hunger_loss_sum, death_count, first_seen_ms,
                last_seen_ms, context_json, entity_support_json,
                representative_memory_ids_json, evidence_basis,
                causal_claim_allowed, updated_at
            ) VALUES (?, ?, 3, 2.4, -3.0, 4.5, 1.5, 1, 100, 300, ?, ?, ?, ?, 0, ?)
            """,
            (
                "agent-source",
                "cluster-plains-zombie",
                json.dumps({
                    "dimension": "overworld",
                    "biome": "plains",
                    "block_below": "minecraft:grass_block",
                    "region_16": [0, 0],
                    "entity_type_ids": [731],
                    "entity_names": ["zombie"],
                }),
                json.dumps({"731": 2}),
                json.dumps([1, 2, 3]),
                "repeated_observed_context_outcomes_not_causal",
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.commit()

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def create_agent(self, agent_id):
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": agent_id,
                "run_id": "bootstrap",
                "sequence": 1,
                "sent_at_ms": 1798000000000,
                "payload": {"health": 20, "hunger": 20, "nearby_entities": []},
            },
        )

    def test_export_contains_only_compact_summaries_and_provenance(self):
        bundle = export_memory_bundle(
            self.connection, "agent-source", minimum_support=2
        )
        self.assertEqual(bundle["format_version"], 2)
        self.assertEqual(bundle["source_agent_id"], "agent-source")
        self.assertEqual(len(bundle["clusters"]), 1)
        cluster = bundle["clusters"][0]
        self.assertEqual(cluster["context"]["entity_names"], ["zombie"])
        self.assertEqual(cluster["episode_count"], 3)
        self.assertAlmostEqual(cluster["mean_reward"], -1.0)
        self.assertAlmostEqual(cluster["mean_health_loss"], 1.5)
        self.assertFalse(cluster["causal_claim_allowed"])
        self.assertEqual(len(bundle["semantic_associations"]), 1)
        association = bundle["semantic_associations"][0]
        self.assertEqual(association["support_count"], 6)
        self.assertEqual(association["distinct_run_count"], 4)
        self.assertEqual(association["evidence_label"], "repeated_observed_association")
        self.assertFalse(association["causal_claim_allowed"])
        self.assertNotIn("raw_observations", bundle)

    def test_import_keeps_shared_memory_separate_from_local_memory(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        result = import_memory_bundle(self.connection, "agent-target", bundle)
        self.assertEqual(result["clusters_imported"], 1)
        self.assertEqual(result["semantic_associations_imported"], 1)
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM consolidated_memory_clusters WHERE agent_id = 'agent-target'"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM semantic_associations WHERE agent_id = 'agent-target'"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM transferred_semantic_associations WHERE target_agent_id = 'agent-target'"
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM transferred_memory_clusters WHERE target_agent_id = 'agent-target'"
            ).fetchone()[0],
            1,
        )

    def test_import_is_idempotent(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        first = import_memory_bundle(self.connection, "agent-target", bundle)
        second = import_memory_bundle(self.connection, "agent-target", bundle)
        self.assertEqual(first["clusters_imported"], 1)
        self.assertEqual(second["clusters_imported"], 0)
        self.assertEqual(second["clusters_skipped"], 1)
        self.assertEqual(second["semantic_associations_imported"], 0)
        self.assertEqual(second["semantic_associations_skipped"], 1)

    def test_retrieval_preserves_source_identity(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", bundle)
        results = retrieve_transferred_memories(
            self.connection,
            "agent-target",
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [{"entity_type_id": 731}],
            },
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source_agent_id"], "agent-source")
        self.assertEqual(results[0]["memory_origin"], "transferred_observational_summary")
        self.assertFalse(results[0]["causal_claim_allowed"])

    def test_transferred_recall_candidate_scan_is_bounded_and_reports_cap(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", bundle)
        results = retrieve_transferred_memories(
            self.connection,
            "agent-target",
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [{"entity_type_id": 731}],
            },
            candidate_limit=1,
        )
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["candidate_scan_capped"])

    def test_transferred_semantic_retrieval_keeps_source_provenance(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", bundle)
        results = retrieve_transferred_semantic_associations(
            self.connection,
            "agent-target",
            {
                "nearby_entities": [
                    {"name": "zombie", "type": "mob", "distance": 2.0}
                ],
                "inventory": {
                    "slots": [
                        {"slot": 9, "item": {"name": "iron_ingot", "count": 2}}
                    ]
                },
            },
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source_agent_id"], "agent-source")
        self.assertEqual(results[0]["related_concepts"], [])
        self.assertEqual(
            set(results[0]["matched_concepts"]),
            {"entity:zombie", "item:iron_ingot"},
        )
        self.assertEqual(
            results[0]["memory_origin"],
            "transferred_semantic_association",
        )
        self.assertFalse(results[0]["causal_claim_allowed"])

    def test_transferred_recall_matches_stable_names_across_registry_versions(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", bundle)
        results = retrieve_transferred_memories(
            self.connection,
            "agent-target",
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [
                    {"entity_type_id": 999, "name": "zombie"}
                ],
            },
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["entity_match_basis"], "stable_entity_names")
        self.assertGreater(results[0]["similarity"], 0.9)

    def test_unrelated_context_is_not_recalled(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", bundle)
        results = retrieve_transferred_memories(
            self.connection,
            "agent-target",
            {
                "environment": {"dimension": "the_end", "biome": "end_barrens"},
                "nearby_entities": [{"entity_type_id": 99999}],
            },
        )
        self.assertEqual(results, [])

    def test_self_transfer_is_rejected(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        with self.assertRaisesRegex(ValueError, "cannot import its own"):
            import_memory_bundle(self.connection, "agent-source", bundle)

    def test_corrupted_bundle_digest_is_rejected(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["clusters"][0]["mean_reward"] = 900.0
        with self.assertRaisesRegex(ValueError, "integrity check"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_causal_claim_is_rejected_even_with_valid_digest(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["clusters"][0]["causal_claim_allowed"] = True
        unsigned = {key: value for key, value in bundle.items() if key != "bundle_sha256"}
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "causal claims are prohibited"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_transferred_semantic_causal_claim_is_rejected(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["semantic_associations"][0]["causal_claim_allowed"] = True
        unsigned = {key: value for key, value in bundle.items() if key != "bundle_sha256"}
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(
                unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "causal claims are prohibited"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_newer_source_summary_refreshes_existing_import(self):
        first_bundle = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", first_bundle)
        self.connection.execute(
            """
            UPDATE consolidated_memory_clusters
            SET episode_count = 4, score_sum = 3.2, reward_sum = -2.0,
                health_loss_sum = 5.0, hunger_loss_sum = 2.0,
                death_count = 1
            WHERE agent_id = 'agent-source'
              AND cluster_key = 'cluster-plains-zombie'
            """
        )
        self.connection.execute(
            """
            UPDATE semantic_associations
            SET support_count = 7, distinct_run_count = 5,
                distinct_context_count = 3
            WHERE agent_id = 'agent-source'
              AND concept_a = 'entity:zombie'
              AND concept_b = 'item:iron_ingot'
            """
        )
        self.connection.commit()
        updated_bundle = export_memory_bundle(self.connection, "agent-source")
        result = import_memory_bundle(self.connection, "agent-target", updated_bundle)
        self.assertEqual(result["clusters_imported"], 1)
        row = self.connection.execute(
            """
            SELECT episode_count, mean_reward
            FROM transferred_memory_clusters
            WHERE target_agent_id = 'agent-target'
              AND source_agent_id = 'agent-source'
            """
        ).fetchone()
        self.assertEqual(row["episode_count"], 4)
        self.assertAlmostEqual(row["mean_reward"], -0.5)
        semantic_row = self.connection.execute(
            """
            SELECT support_count, distinct_run_count, distinct_context_count
            FROM transferred_semantic_associations
            WHERE target_agent_id = 'agent-target' AND source_agent_id = 'agent-source'
            """
        ).fetchone()
        self.assertEqual(semantic_row["support_count"], 7)
        self.assertEqual(semantic_row["distinct_run_count"], 5)
        self.assertEqual(semantic_row["distinct_context_count"], 3)
        repeated = import_memory_bundle(self.connection, "agent-target", updated_bundle)
        self.assertEqual(repeated["clusters_imported"], 0)
        self.assertEqual(repeated["clusters_skipped"], 1)

    def test_legacy_bundle_without_semantic_associations_is_accepted(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle.pop("semantic_associations")
        unsigned = {key: value for key, value in bundle.items() if key != "bundle_sha256"}
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(
                unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        ).hexdigest()
        result = import_memory_bundle(self.connection, "agent-target", bundle)
        self.assertEqual(result["clusters_imported"], 1)
        self.assertEqual(result["semantic_associations_received"], 0)
        self.assertEqual(result["semantic_associations_imported"], 0)

    def test_lower_support_transfer_does_not_replace_newer_import(self):
        first = export_memory_bundle(self.connection, "agent-source")
        import_memory_bundle(self.connection, "agent-target", first)
        self.connection.execute(
            """
            UPDATE consolidated_memory_clusters
            SET episode_count = 2, score_sum = 1.6
            WHERE agent_id = 'agent-source'
              AND cluster_key = 'cluster-plains-zombie'
            """
        )
        self.connection.execute(
            """
            UPDATE semantic_associations
            SET support_count = 3, distinct_run_count = 2,
                distinct_context_count = 1, evidence_label = 'co_occurrence_only'
            WHERE agent_id = 'agent-source'
              AND concept_a = 'entity:zombie'
              AND concept_b = 'item:iron_ingot'
            """
        )
        self.connection.commit()
        reduced = export_memory_bundle(
            self.connection, "agent-source", minimum_support=2
        )
        result = import_memory_bundle(self.connection, "agent-target", reduced)
        self.assertEqual(result["clusters_imported"], 0)
        self.assertEqual(result["semantic_associations_imported"], 0)
        self.assertEqual(
            self.connection.execute(
                """
                SELECT episode_count FROM transferred_memory_clusters
                WHERE target_agent_id = 'agent-target'
                  AND source_agent_id = 'agent-source'
                """
            ).fetchone()[0],
            3,
        )
        self.assertEqual(
            self.connection.execute(
                """
                SELECT support_count FROM transferred_semantic_associations
                WHERE target_agent_id = 'agent-target'
                  AND source_agent_id = 'agent-source'
                """
            ).fetchone()[0],
            6,
        )

    def test_transfer_rejects_invalid_or_duplicate_stable_entity_names(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["clusters"][0]["context"]["entity_names"] = ["zombie", " ZOMBIE "]
        # Recalculate the digest so validation reaches the semantic field check.
        unsigned = {
            key: value for key, value in bundle.items() if key != "bundle_sha256"
        }
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "entity_names"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_legacy_v1_bundle_without_entity_names_remains_importable(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["format_version"] = 1
        for cluster in bundle["clusters"]:
            cluster["context"].pop("entity_names", None)
        unsigned = {
            key: value for key, value in bundle.items() if key != "bundle_sha256"
        }
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()

        result = import_memory_bundle(self.connection, "agent-target", bundle)
        self.assertEqual(result["clusters_imported"], 1)
        recalled = retrieve_transferred_memories(
            self.connection,
            "agent-target",
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [{"entity_type_id": 731}],
            },
        )
        self.assertEqual(len(recalled), 1)
        self.assertEqual(recalled[0]["entity_match_basis"], "legacy_registry_ids")

    def test_unknown_transfer_version_is_rejected(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["format_version"] = 999
        with self.assertRaisesRegex(ValueError, "unsupported"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_boolean_transfer_version_is_rejected(self):
        bundle = export_memory_bundle(self.connection, "agent-source")
        bundle["format_version"] = True
        unsigned = {
            key: value for key, value in bundle.items() if key != "bundle_sha256"
        }
        bundle["bundle_sha256"] = hashlib.sha256(
            json.dumps(unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "unsupported transfer bundle version"):
            import_memory_bundle(self.connection, "agent-target", bundle)

    def test_transfer_schema_is_additive(self):
        version_before = self.connection.execute("PRAGMA user_version").fetchone()[0]
        initialize_transfer_schema(self.connection)
        initialize_transfer_schema(self.connection)
        version_after = self.connection.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version_before, version_after)
        self.assertEqual(self.connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
