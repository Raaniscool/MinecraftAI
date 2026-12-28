"""Tests for provenance-preserving semantic co-occurrence memory."""
from __future__ import annotations

import json
import tempfile
import unittest
import zlib
from pathlib import Path

from memory.semantic import (
    extract_concept_nodes,
    initialize_semantic_memory_schema,
    mine_semantic_associations,
    preview_semantic_associations,
    recall_semantic_associations,
)
from memory.store import open_database, record_message


BASE_TIME = 1_798_000_000_000


class SemanticMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "semantic.sqlite3")
        self.agent_id = "semantic-agent"

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def add_episode(
        self,
        index: int,
        *,
        biome: str = "plains",
        include_player: bool = False,
        item_name: str = "iron_ingot",
    ) -> int:
        run_id = f"semantic-run-{index}"
        entities = [
            {
                "entity_type_id": 54,
                "name": "zombie",
                "type": "mob",
                "distance": 3.5,
                "username": None,
            }
        ]
        if include_player:
            entities.append({
                "entity_type_id": 0,
                "name": "player",
                "type": "player",
                "distance": 1.0,
                "username": "another-player",
            })
        payload = {
            "position": {"x": float(index * 20), "y": 64.0, "z": 0.0},
            "health": 18,
            "hunger": 17,
            "environment": {
                "dimension": "overworld",
                "biome": biome,
                "block_below": "minecraft:grass_block",
                "block_below_type_id": 2,
            },
            "nearby_entities": entities,
            "inventory": {
                "slots": [
                    {
                        "slot": 9,
                        "item": {
                            "name": item_name,
                            "display_name": item_name,
                            "count": 3,
                            "type": 265,
                        },
                    },
                    {
                        "slot": 10,
                        "item": {
                            "name": "stick",
                            "display_name": "Stick",
                            "count": 2,
                            "type": 280,
                        },
                    },
                ]
            },
        }
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": self.agent_id,
                "run_id": run_id,
                "sequence": 1,
                "sent_at_ms": BASE_TIME + index * 1000,
                "payload": payload,
            },
        )
        cursor = self.connection.execute(
            """
            INSERT INTO important_episodes(
                agent_id, run_id, sequence, salience, surprise, reason_code, created_at
            ) VALUES (?, ?, 1, 0.8, 0.7, 'semantic_test', ?)
            """,
            (
                self.agent_id,
                run_id,
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def test_extracts_named_concepts_and_ignores_player_entities(self):
        nodes = extract_concept_nodes({
            "environment": {
                "dimension": "overworld",
                "biome": "plains",
                "block_below": "minecraft:grass_block",
            },
            "nearby_entities": [
                {"name": "zombie", "type": "mob", "distance": 2.0},
                {"name": "player", "type": "player", "username": "other"},
            ],
            "inventory": {
                "slots": [
                    {"item": {"name": "iron_ingot", "count": 2}},
                ]
            },
        })
        self.assertIn("dimension:overworld", nodes)
        self.assertIn("biome:plains", nodes)
        self.assertIn("block:minecraft:grass_block", nodes)
        self.assertIn("entity:zombie", nodes)
        self.assertIn("item:iron_ingot", nodes)
        self.assertNotIn("entity:player", nodes)

    def test_extractor_uses_interaction_crafting_and_curiosity_concepts(self):
        nodes = extract_concept_nodes({
            "environment": {"dimension": "overworld"},
            "interaction": {
                "candidates": [{"block_name": "chest"}],
            },
            "block_autonomy": {
                "candidates": [{"block_name": "oak_log"}],
            },
            "crafting": {
                "candidates": [{"output": "oak_planks"}],
            },
            "curiosity": {
                "visible_block_types": ["stone"],
                "new_block_types": ["deepslate"],
                "new_entity_types": ["skeleton"],
                "new_item_types": ["diamond"],
            },
        })
        self.assertIn("block:chest", nodes)
        self.assertIn("block:oak_log", nodes)
        self.assertIn("item:oak_planks", nodes)
        self.assertIn("block:stone", nodes)
        self.assertIn("block:deepslate", nodes)
        self.assertIn("entity:skeleton", nodes)
        self.assertIn("item:diamond", nodes)

    def test_semantic_preview_is_read_only_and_reports_support(self):
        self.add_episode(1)
        self.add_episode(2)
        before_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        result = preview_semantic_associations(
            self.connection,
            self.agent_id,
            pair_limit=8,
        )
        after_tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertTrue(result["read_only"])
        self.assertEqual(result["episodes_scanned"], 2)
        self.assertGreater(result["unique_pairs"], 0)
        self.assertEqual(before_tables, after_tables)
        self.assertFalse(result["top_associations"][0]["causal_claim_allowed"])

    def test_repeated_association_requires_support_across_runs_and_contexts(self):
        for index in range(5):
            self.add_episode(index, biome="plains" if index < 3 else "forest")
        result = mine_semantic_associations(self.connection, self.agent_id)
        self.assertEqual(result["episodes_scanned"], 5)
        self.assertGreater(result["new_episode_pair_links"], 0)
        row = self.connection.execute(
            """
            SELECT support_count, distinct_run_count, distinct_context_count,
                   evidence_label, causal_claim_allowed
            FROM semantic_associations
            WHERE agent_id = ? AND concept_a = 'entity:zombie'
              AND concept_b = 'item:iron_ingot'
            """,
            (self.agent_id,),
        ).fetchone()
        self.assertEqual(row["support_count"], 5)
        self.assertEqual(row["distinct_run_count"], 5)
        self.assertEqual(row["distinct_context_count"], 2)
        self.assertEqual(row["evidence_label"], "repeated_observed_association")
        self.assertEqual(row["causal_claim_allowed"], 0)

    def test_recall_matches_current_concepts_and_returns_related_concepts(self):
        self.add_episode(1)
        self.add_episode(2)
        mine_semantic_associations(self.connection, self.agent_id)
        recalled = recall_semantic_associations(
            self.connection,
            self.agent_id,
            {
                "environment": {
                    "dimension": "overworld",
                    "biome": "plains",
                    "block_below": "minecraft:grass_block",
                },
                "nearby_entities": [{"name": "zombie", "type": "mob"}],
            },
            minimum_support=2,
        )
        self.assertTrue(recalled)
        zombie_links = [
            item for item in recalled
            if "entity:zombie" in item["matched_concepts"]
        ]
        self.assertTrue(zombie_links)
        self.assertTrue(
            any("item:iron_ingot" in item["related_concepts"] for item in zombie_links)
        )
        self.assertTrue(all(not item["causal_claim_allowed"] for item in recalled))

    def test_mining_is_idempotent(self):
        for index in range(3):
            self.add_episode(index)
        first = mine_semantic_associations(self.connection, self.agent_id)
        second = mine_semantic_associations(self.connection, self.agent_id)
        self.assertGreater(first["new_episode_pair_links"], 0)
        self.assertEqual(second["new_episode_pair_links"], 0)
        self.assertEqual(second["episodes_scanned"], 0)
        self.assertEqual(second["pending_episodes_remaining"], 0)
        self.assertEqual(
            self.connection.execute(
                """
                SELECT support_count FROM semantic_associations
                WHERE agent_id = ? AND concept_a = 'entity:zombie'
                  AND concept_b = 'item:iron_ingot'
                """,
                (self.agent_id,),
            ).fetchone()[0],
            3,
        )

    def test_preview_only_shows_unprocessed_episodes_after_incremental_mining(self):
        for index in range(5):
            self.add_episode(index)
        initial = preview_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(initial["episodes_scanned"], 2)

        first = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(first["pending_episodes_remaining"], 3)

        preview = preview_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(preview["episodes_scanned"], 2)

        second = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(second["pending_episodes_remaining"], 1)

        final_preview = preview_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(final_preview["episodes_scanned"], 1)

    def test_incremental_batches_reach_episodes_beyond_the_first_limit(self):
        for index in range(5):
            self.add_episode(index)
        first = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        second = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        third = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(first["episodes_scanned"], 2)
        self.assertEqual(first["pending_episodes_remaining"], 3)
        self.assertEqual(second["episodes_scanned"], 2)
        self.assertEqual(second["pending_episodes_remaining"], 1)
        self.assertEqual(third["episodes_scanned"], 1)
        self.assertEqual(third["pending_episodes_remaining"], 0)
        row = self.connection.execute(
            """
            SELECT support_count FROM semantic_associations
            WHERE agent_id = ? AND concept_a = 'entity:zombie'
              AND concept_b = 'item:iron_ingot'
            """,
            (self.agent_id,),
        ).fetchone()
        self.assertEqual(row["support_count"], 5)

    def test_episodes_without_concepts_do_not_block_later_batches(self):
        for index in range(2):
            run_id = f"empty-run-{index}"
            record_message(self.connection, {
                "protocol_version": 1, "message_type": "observation",
                "agent_id": self.agent_id, "run_id": run_id,
                "sequence": 1, "sent_at_ms": BASE_TIME + index,
                "payload": {"health": 20, "hunger": 20, "nearby_entities": []},
            })
            self.connection.execute(
                """
                INSERT INTO important_episodes(
                    agent_id, run_id, sequence, salience, surprise, reason_code, created_at
                ) VALUES (?, ?, 1, 0.8, 0.7, 'empty_context', ?)
                """,
                (self.agent_id, run_id, "2026-12-25T00:00:00.000+00:00"),
            )
        self.connection.commit()
        self.add_episode(10)
        self.add_episode(11)
        first = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        second = mine_semantic_associations(
            self.connection, self.agent_id, episode_limit=2
        )
        self.assertEqual(first["episodes_scanned"], 2)
        self.assertEqual(first["episodes_without_pairs"], 2)
        self.assertEqual(first["pending_episodes_remaining"], 2)
        self.assertEqual(second["episodes_scanned"], 2)
        self.assertEqual(second["new_episode_pair_links"] > 0, True)
        self.assertEqual(second["pending_episodes_remaining"], 0)

    def test_legacy_pair_rows_backfill_scan_markers(self):
        self.add_episode(1)
        mine_semantic_associations(self.connection, self.agent_id)
        self.connection.execute("DELETE FROM semantic_episode_scans")
        self.connection.commit()
        initialize_semantic_memory_schema(self.connection)
        count = self.connection.execute(
            "SELECT COUNT(*) FROM semantic_episode_scans"
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_one_episode_does_not_get_promoted(self):
        self.add_episode(1)
        mine_semantic_associations(self.connection, self.agent_id)
        row = self.connection.execute(
            """
            SELECT evidence_label FROM semantic_associations
            WHERE agent_id = ? AND concept_a = 'entity:zombie'
              AND concept_b = 'item:iron_ingot'
            """,
            (self.agent_id,),
        ).fetchone()
        self.assertEqual(row["evidence_label"], "co_occurrence_only")

    def test_compressed_payloads_are_read(self):
        memory_id = self.add_episode(1)
        rows = self.connection.execute(
            "SELECT record_id, payload_json FROM records WHERE agent_id = ?",
            (self.agent_id,),
        ).fetchall()
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_zlib BLOB")
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_codec TEXT")
        for row in rows:
            self.connection.execute(
                """
                UPDATE records
                SET payload_json = '{}', payload_zlib = ?, payload_codec = 'zlib-json-v1'
                WHERE record_id = ?
                """,
                (zlib.compress(row["payload_json"].encode("utf-8"), level=6), row["record_id"]),
            )
        self.connection.commit()
        result = mine_semantic_associations(self.connection, self.agent_id)
        self.assertEqual(result["episodes_scanned"], 1)
        self.assertGreater(result["new_episode_pair_links"], 0)
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM important_episodes WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()[0],
            1,
        )

    def test_schema_is_additive_and_foreign_keys_remain_valid(self):
        self.add_episode(1)
        before_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        before_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        initialize_semantic_memory_schema(self.connection)
        initialize_semantic_memory_schema(self.connection)
        self.assertEqual(
            self.connection.execute("PRAGMA user_version").fetchone()[0],
            before_version,
        )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            before_records,
        )
        self.assertEqual(self.connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invalid_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            mine_semantic_associations(self.connection, "", episode_limit=10)
        with self.assertRaises(ValueError):
            mine_semantic_associations(self.connection, self.agent_id, episode_limit=0)
        with self.assertRaises(ValueError):
            recall_semantic_associations(
                self.connection, self.agent_id, {}, minimum_support=0
            )


if __name__ == "__main__":
    unittest.main()
